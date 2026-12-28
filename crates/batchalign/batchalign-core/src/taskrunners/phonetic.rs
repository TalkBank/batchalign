//! Extract phonological units, dispatch acoustic inference, and add typed `%pho`.

use crate::base::{
    BAValue, Chat, Dispatcher, ProgressEvent, ProgressSink, ScaledProgress, Task, TaskInput,
    TaskRunner,
};
use crate::proto::phonetic::{PhoneticInput, PhoneticOutput, PhoneticUnit, PhoneticUtterance};
use crate::utils::{BAError, BAResult, PROVENANCE_PREFIX, SourceId, prepare_pcm};
use async_trait::async_trait;
use std::sync::Arc;
use talkbank_model::alignment::helpers::{TierDomain, collect_tier_items};
use talkbank_model::model::{Header, TranscriptName, UserDefinedDependentTier};
use talkbank_model::{
    DependentTier, ErrorCode, ErrorCollector, Line, NonEmptyString, ParseValidateOptions, PhoTier,
    PhoTierType, Severity,
};

pub struct PhoneticTaskRunner;

impl PhoneticTaskRunner {
    /// Keep the Phon tiers attached to their utterances, including on reruns.
    /// Only their agreement with the replacement %pho is inapplicable. Still
    /// check syntax, the %mod side of alignments, interval bounds, etc.
    pub fn parse_chat(text: &str, source_id: SourceId) -> BAResult<Chat> {
        let ast = talkbank_transform::parse_and_validate(text, ParseValidateOptions::default())
            .map_err(|error| BAError::Parse(error.to_string()))?;
        let errors = ErrorCollector::new();
        let validated = ast.validate_into(&errors, TranscriptName::Anonymous);
        let mut diagnostics = errors.into_vec();
        diagnostics.retain(|error| {
            !matches!(
                error.code,
                ErrorCode::PhosylReconstructionMismatch
                    | ErrorCode::PhoalnPhoReconstructionMismatch
                    | ErrorCode::XphointPhoneReconstructionMismatch
                    | ErrorCode::XphointGroupCountMismatch
            )
        });
        if diagnostics.iter().any(|e| e.severity == Severity::Error) {
            let details = diagnostics
                .iter()
                .map(ToString::to_string)
                .collect::<Vec<_>>()
                .join("\n");
            return Err(BAError::Validation(format!("\n{details}")));
        }
        let mut chat = Chat::from_validated_ast(validated, source_id);
        chat.phonetic_comparison = true;
        Ok(chat)
    }
}

#[async_trait]
impl TaskRunner for PhoneticTaskRunner {
    const TASK: Task = Task::Phonetic;

    async fn apply(
        &self,
        value: &mut BAValue,
        dispatcher: &dyn Dispatcher,
        sink: Arc<dyn ProgressSink>,
    ) -> BAResult<()> {
        let chat = match value {
            BAValue::Chat(chat) => chat,
            BAValue::Failed { .. } => return Ok(()),
            other => {
                return Err(BAError::Validation(format!(
                    "phonetic requires CHAT, got {}",
                    other.kind()
                )));
            }
        };
        let utterances = extract_utterances(chat)?;
        if utterances.is_empty() {
            return Ok(());
        }
        let media = chat
            .media()
            .cloned()
            .or_else(|| super::media::sibling_media(chat))
            .ok_or_else(|| {
                BAError::Validation("phonetic requires @Media or sibling audio".into())
            })?;
        let input = PhoneticInput {
            source_id: chat.source_id().clone(),
            audio: prepare_pcm(&media)
                .map_err(|err| BAError::Internal(format!("audio_prep: {err:#}")))?,
            language: chat.primary_language().unwrap_or_default(),
            utterances: utterances.clone(),
        };
        sink.emit(ProgressEvent::stage_started(
            chat.source_id(),
            Task::Phonetic,
        ));
        let progress = Arc::new(ScaledProgress::new(
            sink.clone(),
            chat.source_id().clone(),
            Task::Phonetic,
            1,
        ));
        progress.start_step();
        let output: PhoneticOutput = dispatcher
            .dispatch_with_progress(TaskInput::Phonetic(input), progress)
            .await?
            .try_into()?;
        inject_tiers(chat, &utterances, output)?;
        sink.emit(ProgressEvent::stage_injected(
            chat.source_id(),
            Task::Phonetic,
        ));
        Ok(())
    }
}

fn extract_utterances(chat: &Chat) -> BAResult<Vec<PhoneticUtterance>> {
    let mut utterances = Vec::new();
    // A file with Phon annotations but no original %pho has no %xpho
    // after its first run. Do not archive our own predictions on a rerun.
    let already_processed = chat.ast().headers().any(|header| {
        let Header::Comment { content } = header else {
            return false;
        };
        let text = content.to_chat_string();
        text.starts_with(PROVENANCE_PREFIX) && text.contains("| phonetic: ")
    });
    for (index, line) in chat.ast().lines.as_slice().iter().enumerate() {
        let Line::Utterance(utterance) = line else {
            continue;
        };
        if utterance.pho_tier().is_some() {
            let tiers = &utterance.dependent_tiers;
            let from_phon = tiers.iter().any(|entry| {
                matches!(
                    entry.tier,
                    DependentTier::Modsyl(_)
                        | DependentTier::Phosyl(_)
                        | DependentTier::Phoaln(_)
                        | DependentTier::Xphoint(_)
                )
            });
            if !from_phon || already_processed || tiers.iter().any(|entry| entry.kind() == "xpho") {
                continue;
            }
        }
        let units: Vec<_> = collect_tier_items(&utterance.main.content.content, TierDomain::Pho)
            .into_iter()
            .map(|position| PhoneticUnit {
                pause: position.description.as_deref() == Some("pause"),
                text: position.text,
            })
            .collect();
        if units.is_empty() {
            continue;
        }
        let Some(timing) = utterance
            .main
            .content
            .bullet
            .as_ref()
            .map(|bullet| &bullet.timing)
            .filter(|timing| timing.end_ms > timing.start_ms)
        else {
            continue;
        };
        utterances.push(PhoneticUtterance {
            index,
            start_ms: timing.start_ms,
            end_ms: timing.end_ms,
            units,
        });
    }
    Ok(utterances)
}

fn inject_tiers(
    chat: &mut Chat,
    inputs: &[PhoneticUtterance],
    output: PhoneticOutput,
) -> BAResult<()> {
    if inputs.len() != output.utterances.len() {
        return Err(BAError::Worker(
            "phonetic: utterance/output count mismatch".into(),
        ));
    }
    // Validate every result before changing the original AST.
    let mut revised = Chat::from_validated_ast(chat.ast().clone(), chat.source_id().clone());
    revised.phonetic_comparison = true;
    if let Some(media) = chat.media().cloned() {
        revised = revised.with_media(media);
    }
    let english = chat.primary_language().as_deref() == Some("eng");
    for (input, mut result) in inputs.iter().zip(output.utterances) {
        if result.index != input.index || result.ipa.len() != input.units.len() {
            return Err(BAError::Worker(
                "phonetic: result unit ownership mismatch".into(),
            ));
        }
        for (unit, ipa) in input.units.iter().zip(&result.ipa) {
            if (unit.pause && ipa != &unit.text)
                || ipa.is_empty()
                || ipa.chars().any(|ch| ch.is_whitespace() || ch.is_control())
            {
                return Err(BAError::Worker(format!(
                    "phonetic: invalid IPA unit {ipa:?}"
                )));
            }
        }
        if english {
            for (unit, ipa) in input.units.iter().zip(&mut result.ipa) {
                if !unit.pause {
                    normalize_english_initial_stop(ipa);
                }
            }
        }
        let Line::Utterance(utterance) = &mut revised.ast_mut().lines.as_mut_slice()[input.index]
        else {
            unreachable!()
        };
        // Archive only when a validated replacement is ready. Untimed
        // records and files with failed inference keep the original %pho.
        for entry in &mut utterance.dependent_tiers {
            if let DependentTier::Pho(original) = &entry.tier {
                let content = NonEmptyString::new(original.to_content())
                    .map_err(|_| BAError::Validation("phonetic: empty original %pho".into()))?;
                entry.tier = DependentTier::UserDefined(UserDefinedDependentTier {
                    label: NonEmptyString::new_unchecked("xpho"),
                    content: Some(content),
                    span: original.span,
                });
            }
        }
        utterance
            .dependent_tiers
            .push(DependentTier::Pho(PhoTier::from_tokens(PhoTierType::Pho, result.ipa)).into());
    }
    revised.validate_stage_output(Task::Phonetic)?;
    *chat = revised;
    Ok(())
}

/// Convert Xeus's phonetic VOT distinction to English transcription conventions.
/// Apply once at each unit's onset, without consulting spelling: unaspirated
/// p/t/k become b/d/ɡ, while aspirated pʰ/tʰ/kʰ become p/t/k.
fn normalize_english_initial_stop(ipa: &mut String) {
    let onset = ipa.trim_start_matches(['ˈ', 'ˌ']);
    let offset = ipa.len() - onset.len();
    // An affricate beginning with t is a separate phone, not an initial stop.
    if onset.starts_with("tʃ") || onset.starts_with("t͡") || onset.starts_with("t͜") {
        return;
    }
    // Match aspiration first, and replace only once to avoid cascading pʰ→p→b.
    for (prefix, replacement) in [
        ("pʰ", "p"),
        ("tʰ", "t"),
        ("kʰ", "k"),
        ("p", "b"),
        ("t", "d"),
        ("k", "ɡ"),
    ] {
        if onset.starts_with(prefix) {
            ipa.replace_range(offset..offset + prefix.len(), replacement);
            return;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::proto::phonetic::PhoneticResult;
    use crate::utils::SourceId;

    fn chat(content: &str) -> Chat {
        let linkage = if content.contains('\u{15}') {
            "audio"
        } else {
            "audio, unlinked"
        };
        Chat::parse(&format!("@UTF8\n@Begin\n@Languages:\teng\n@Participants:\tPAR Participant\n@ID:\teng|test|PAR|||||Participant|||\n@Media:\tsample, {linkage}\n{content}@End\n"), SourceId::try_new("test.cha").unwrap()).unwrap()
    }

    #[test]
    fn normalizes_english_initial_stops() {
        for (raw, expected) in [
            ("pæt", "bæt"),
            ("tɔɡ", "dɔɡ"),
            ("kəʊ", "ɡəʊ"),
            ("pʰæt", "pæt"),
            ("tʰɑp", "tɑp"),
            ("kʰɪk", "kɪk"),
            ("ˈpæt", "ˈbæt"),
            ("ˌkʰæt", "ˌkæt"),
            ("spæt", "spæt"),
            ("ətæk", "ətæk"),
            ("bɪɡ", "bɪɡ"),
            ("tʃɪp", "tʃɪp"),
            ("ˈt͡ʃɪp", "ˈt͡ʃɪp"),
            ("t͜ʃɪp", "t͜ʃɪp"),
            ("…", "…"),
            ("", ""),
        ] {
            let mut ipa = raw.to_owned();
            normalize_english_initial_stop(&mut ipa);
            assert_eq!(ipa, expected, "{raw}");
        }
    }

    #[test]
    fn injects_stop_corrections_only_for_english_and_preserves_pauses() {
        for (language, expected) in [
            ("eng", "bæt dɔɡ ɡəʊ pæt tɑp kɪk (.)"),
            ("fra", "pæt tɔɡ kəʊ pʰæt tʰɑp kʰɪk (.)"),
        ] {
            let original = chat("*PAR:\tbat dog go pat top kick (.) . \u{15}0_1000\u{15}\n");
            let mut source = Chat::parse(
                &original.to_chat().replace("eng", language),
                original.source_id().clone(),
            )
            .unwrap();
            let inputs = extract_utterances(&source).unwrap();
            let output = PhoneticOutput {
                source_id: source.source_id().clone(),
                utterances: vec![PhoneticResult {
                    index: inputs[0].index,
                    ipa: ["pæt", "tɔɡ", "kəʊ", "pʰæt", "tʰɑp", "kʰɪk", "(.)"]
                        .map(str::to_owned)
                        .to_vec(),
                }],
            };
            inject_tiers(&mut source, &inputs, output).unwrap();
            let serialized = source.to_chat();
            assert!(
                serialized.contains(&format!("%pho:\t{expected}\n")),
                "{serialized}"
            );
            Chat::parse(&serialized, source.source_id().clone()).unwrap();
        }
    }

    #[test]
    fn extracts_phonological_positions_including_retraces_and_pauses() {
        let source = chat("*PAR:\t<the cat> [/] the (.) dog . \u{15}0_1000\u{15}\n");
        let utterances = extract_utterances(&source).unwrap();
        let texts: Vec<_> = utterances[0]
            .units
            .iter()
            .map(|unit| unit.text.as_str())
            .collect();
        assert_eq!(texts, ["the", "cat", "the", "(.)", "dog"]);
        assert!(utterances[0].units[3].pause);
    }

    #[test]
    fn only_phonetic_accepts_the_comparison_output() {
        let source = chat(
            "*PAR:\ttape . \u{15}0_1000\u{15}\n%mod:\ttap\n%pho:\ttep\n%xphosyl:\tt:Oe:Np:E\n%xphoaln:\tt↔t,a↔e,p↔p\n",
        );
        let text = source
            .to_chat()
            .replace("%pho:\ttep", "%xpho:\ttep\n%pho:\ttap");
        let id = source.source_id().clone();
        let err = Chat::parse(&text, id.clone()).unwrap_err().to_string();
        assert!(err.contains("E738") && err.contains("E741"), "{err}");
        let comparison = PhoneticTaskRunner::parse_chat(&text, id).unwrap();
        assert!(extract_utterances(&comparison).unwrap().is_empty());
    }

    #[test]
    fn leaves_untimed_phon_and_ordinary_pho_untouched() {
        let source = chat(
            "*PAR:\tcat .\n%pho:\tkæt\n%xphosyl:\tk:Oæ:Nt:C\n*PAR:\tdog . \u{15}0_1000\u{15}\n%pho:\tdɔɡ\n",
        );
        assert!(extract_utterances(&source).unwrap().is_empty());
    }

    #[test]
    fn preserves_existing_pho_without_requiring_timing() {
        let source = chat("*PAR:\tcat .\n%pho:\tkæt\n");
        assert!(extract_utterances(&source).unwrap().is_empty());
    }

    #[test]
    fn skips_untimed_utterances() {
        let source = chat("*PAR:\tcat .\n*PAR:\tdog .\n");
        assert!(extract_utterances(&source).unwrap().is_empty());
    }

    #[test]
    fn inserts_pho_only_for_timed_utterances_in_a_mixed_transcript() {
        let mut source = chat("*PAR:\tcat .\n*PAR:\tdog . \u{15}1000_2000\u{15}\n*PAR:\tbird .\n");
        let inputs = extract_utterances(&source).unwrap();
        assert_eq!(inputs.len(), 1);
        assert_eq!(inputs[0].units[0].text, "dog");
        assert_eq!((inputs[0].start_ms, inputs[0].end_ms), (1000, 2000));
        let output = PhoneticOutput {
            source_id: source.source_id().clone(),
            utterances: vec![PhoneticResult {
                index: inputs[0].index,
                ipa: vec!["dɔɡ".into()],
            }],
        };
        inject_tiers(&mut source, &inputs, output).unwrap();
        let serialized = source.to_chat();
        assert_eq!(serialized.matches("%pho:").count(), 1);
        assert!(serialized.contains("*PAR:\tcat .\n*PAR:\tdog ."));
        assert!(serialized.contains("%pho:\tdɔɡ\n*PAR:\tbird ."));
        Chat::parse(&serialized, source.source_id().clone()).unwrap();
    }

    #[test]
    fn phonological_groups_and_replacements_use_original_spoken_positions() {
        let source = chat("*PAR:\t‹the cat› dog [: dogs] &-um &+ca . \u{15}0_1000\u{15}\n");
        let utterances = extract_utterances(&source).unwrap();
        let texts: Vec<_> = utterances[0]
            .units
            .iter()
            .map(|unit| unit.text.as_str())
            .collect();
        assert_eq!(texts, ["‹the cat›", "dog", "&-um", "&+ca"]);
    }

    #[test]
    fn validates_all_results_before_mutating_chat() {
        let mut source =
            chat("*PAR:\tcat . \u{15}0_1000\u{15}\n*PAR:\tdog . \u{15}1000_2000\u{15}\n");
        let before = source.to_chat();
        let inputs = extract_utterances(&source).unwrap();
        let output = PhoneticOutput {
            source_id: source.source_id().clone(),
            utterances: vec![
                PhoneticResult {
                    index: inputs[0].index,
                    ipa: vec!["kæt".into()],
                },
                PhoneticResult {
                    index: inputs[1].index,
                    ipa: vec![],
                },
            ],
        };
        assert!(inject_tiers(&mut source, &inputs, output).is_err());
        assert_eq!(source.to_chat(), before);
    }

    #[test]
    fn inserts_roundtrippable_ipa_without_changing_main_tier() {
        let mut source = chat("*PAR:\tcat . \u{15}0_1000\u{15}\n");
        let inputs = extract_utterances(&source).unwrap();
        let output = PhoneticOutput {
            source_id: source.source_id().clone(),
            utterances: vec![PhoneticResult {
                index: inputs[0].index,
                ipa: vec!["kʰæ̃t".into()],
            }],
        };
        inject_tiers(&mut source, &inputs, output).unwrap();
        let serialized = source.to_chat();
        assert!(serialized.contains("%pho:\tkæ̃t"));
        assert!(serialized.contains("*PAR:\tcat ."));
        Chat::parse(&serialized, source.source_id().clone()).unwrap();
    }
}
