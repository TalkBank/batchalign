//! Project Stanza word splits onto the existing CHAT main tier.
use crate::proto::morphosyntax::{MorphosyntaxOutput, MorphosyntaxToken};
use talkbank_model::alignment::helpers::TierDomain;
use talkbank_model::model::{MainTier, UtteranceContent, Word, WordContent, WordText, WriteChat};
use talkbank_model::validation::{GoverningMarkKind, Validate, ValidationContext};
use talkbank_model::{ErrorCollector, Utterance};
use talkbank_transform::extract::collect_utterance_content;

/// Only commit boundaries that partition each source word exactly. Items
/// excluded from morphology (including retraces) retain their original scope.
pub(super) fn retokenize_main(u: &Utterance, out: &MorphosyntaxOutput) -> Option<MainTier> {
    // These tiers already describe positions in the original main tier.
    if u.wor_tier().is_some()
        || u.pho_tier().is_some()
        || u.mod_tier().is_some()
        || u.sin_tier().is_some()
    {
        return None;
    }
    let mut remaining = out.tokens.as_slice();
    let mut content = Vec::new();
    for item in &u.main.content.content {
        let mut extracted = Vec::new();
        collect_utterance_content(std::slice::from_ref(item), TierDomain::Mor, &mut extracted);
        let mut split = None;
        for source in extracted {
            if source.language_kind() != GoverningMarkKind::Utterance
                && remaining.first().is_some_and(|t| t.text == "xbxxx")
            {
                remaining = &remaining[1..];
                continue;
            }
            let mut suffix = source.text.as_str();
            let start = remaining;
            while !suffix.is_empty() {
                let (token, tail) = remaining.split_first()?;
                if token.text.is_empty() || token.units.is_empty() {
                    return None;
                }
                suffix = suffix.strip_prefix(&token.text)?;
                remaining = tail;
            }
            let used = start.len() - remaining.len();
            if used > 1 {
                let UtteranceContent::Word(word) = item else {
                    return None;
                };
                split = Some(split_word(word, &start[..used])?);
            }
        }
        if let Some(words) = split {
            content.extend(
                words
                    .into_iter()
                    .map(|word| UtteranceContent::Word(Box::new(word))),
            );
        } else {
            content.push(item.clone());
        }
    }
    if !remaining.is_empty() {
        return None;
    }
    let mut main = u.main.clone();
    main.content.content = content.into();
    Some(main)
}

/// Slice the original typed lexical content at Stanza's UTF-8 boundaries.
/// A shortening remains attached to its text. Refuse a split through an
/// annotation or a word-level marker whose new scope would be ambiguous.
fn split_word(word: &Word, tokens: &[MorphosyntaxToken]) -> Option<Vec<Word>> {
    if word.category.is_some()
        || word.form_type.is_some()
        || word.lang.is_some()
        || word.part_of_speech.is_some()
        || word.inline_bullet.is_some()
        || word.word_id.is_some()
    {
        return None;
    }
    let mut parts = word.content.iter().peekable();
    let mut offset = 0;
    let mut result = Vec::with_capacity(tokens.len());
    for token in tokens {
        let mut needed = token.text.len();
        let mut contents = Vec::new();
        while needed > 0 {
            let part = *parts.peek()?;
            let text = match part {
                WordContent::Text(text) => text.as_ref(),
                WordContent::Shortening(text) => text.as_ref(),
                _ => return None,
            };
            let len = needed.min(text.len() - offset);
            let fragment = text.get(offset..offset + len)?;
            contents.push(match part {
                WordContent::Text(_) => WordContent::Text(WordText::new(fragment).ok()?),
                WordContent::Shortening(_) if fragment == text => part.clone(),
                _ => return None,
            });
            offset += len;
            needed -= len;
            if offset == text.len() {
                parts.next();
                offset = 0;
            }
        }
        let raw = contents
            .iter()
            .map(WriteChat::to_chat_string)
            .collect::<String>();
        let piece = Word::new_unchecked(raw, token.text.as_str()).with_content(contents);
        let errors = ErrorCollector::new();
        piece.validate(&ValidationContext::default(), &errors);
        if errors.has_errors() {
            return None;
        }
        result.push(piece);
    }
    parts.peek().is_none().then_some(result)
}
