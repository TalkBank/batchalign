//! CHAT word projection and replacement of document-analysis tiers.
use crate::base::{Chat, ProgressEvent, ProgressSink, Task};
use crate::utils::{BAError, BAResult};
use talkbank_model::alignment::helpers::{WordItem, walk_words};
use talkbank_model::model::dependent_tier::UserDefinedDependentTier;
use talkbank_model::{DependentTier, Line, NonEmptyString, Span};

pub(super) fn collect_inputs(chat: &Chat) -> (Vec<String>, Vec<String>) {
    chat.ast()
        .utterances()
        .map(|u| {
            let mut words = Vec::new();
            walk_words(u.main.content.content.as_slice(), None, &mut |item| {
                let text = match item {
                    WordItem::Word(w) => w.cleaned_text(),
                    WordItem::ReplacedWord(r) => r.word.cleaned_text(),
                    WordItem::Separator(_) => return,
                };
                if !text.is_empty() {
                    words.push(text.to_string());
                }
            });
            (words.join(" "), u.main.speaker.as_str().to_string())
        })
        .unzip()
}

/// Validate all rows before replacing any existing tiers. A blank row clears
/// old results on re-analysis, including utterances that now have no matches.
pub(super) fn replace_tiers(
    chat: &mut Chat,
    task: Task,
    columns: &[(&str, &[String])],
    sink: &dyn ProgressSink,
) -> BAResult<()> {
    let count = chat.ast().utterances().count();
    for (label, rows) in columns {
        if rows.len() != count || rows.iter().any(|s| s.contains(['\r', '\n'])) {
            return Err(BAError::Internal(format!(
                "Invalid %{label} output for {count} utterances"
            )));
        }
    }
    let source = chat.source_id().clone();
    let utterances = chat
        .ast_mut()
        .lines
        .as_mut_slice()
        .iter_mut()
        .filter_map(|line| match line {
            Line::Utterance(u) => Some(u),
            _ => None,
        });
    for (idx, u) in utterances.enumerate() {
        u.dependent_tiers.retain(|entry| {
            !matches!(&entry.tier, DependentTier::UserDefined(t) if
            columns.iter().any(|(label, _)| t.label.as_str() == *label))
        });
        for (label, rows) in columns {
            let text = rows[idx].trim();
            if !text.is_empty() {
                let tier = UserDefinedDependentTier {
                    label: NonEmptyString::new(*label).expect("static tier label"),
                    content: Some(NonEmptyString::new(text).expect("nonempty tier content")),
                    span: Span::DUMMY,
                };
                u.dependent_tiers
                    .push(DependentTier::UserDefined(tier).into());
            }
        }
        sink.emit(ProgressEvent::stage_tick(
            &source,
            task,
            (idx + 1) as u64,
            count as u64,
        ));
    }
    Ok(())
}
