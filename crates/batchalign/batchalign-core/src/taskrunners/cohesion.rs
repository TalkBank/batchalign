//! Annotate local lexical overlap and per-window measurements.
use super::discourse::{collect_inputs, replace_tiers};
use crate::base::{BAValue, Dispatcher, ProgressEvent, ProgressSink, Task, TaskInput, TaskRunner};
use crate::proto::cohesion::{CohesionInput, CohesionOutput};
use crate::utils::{BAError, BAResult};
use async_trait::async_trait;
use std::sync::Arc;

pub struct CohesionTaskRunner;

#[async_trait]
impl TaskRunner for CohesionTaskRunner {
    const TASK: Task = Task::Cohesion;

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
                return Err(BAError::Internal(format!(
                    "Cohesion requires CHAT, got {}",
                    other.kind()
                )));
            }
        };
        sink.emit(ProgressEvent::stage_started(
            chat.source_id(),
            Task::Cohesion,
        ));
        let (utterances, _) = collect_inputs(chat);
        if !utterances.is_empty() {
            let lengths: Vec<_> = utterances
                .iter()
                .map(|s| s.split_whitespace().count())
                .collect();
            let input = CohesionInput {
                source_id: chat.source_id().clone(),
                language: chat.primary_language(),
                utterances,
            };
            let output: CohesionOutput = dispatcher
                .dispatch(TaskInput::Cohesion(input))
                .await?
                .try_into()?;
            let mut marks = Vec::new();
            let mut scores = Vec::new();
            for (idx, row) in output.rows.into_iter().enumerate() {
                if lengths.get(idx) != Some(&row.markers.len()) {
                    return Err(BAError::Internal(format!(
                        "Cohesion marker count mismatch at utterance {idx}"
                    )));
                }
                let marked = if row.markers.iter().all(Option::is_none) {
                    String::new()
                } else {
                    row.markers
                        .iter()
                        .map(|id| id.map_or_else(|| "-".into(), |id| format!("({id})")))
                        .collect::<Vec<_>>()
                        .join(", ")
                };
                marks.push(marked);
                let mut fields = Vec::new();
                for score in row.scores {
                    if score.matched > score.total
                        || !(2..=3).contains(&score.window)
                        || score.category.is_empty()
                        || !score
                            .category
                            .bytes()
                            .all(|b| b.is_ascii_lowercase() || b == b'_')
                    {
                        return Err(BAError::Internal(format!(
                            "Invalid cohesion score at utterance {idx}"
                        )));
                    }
                    let key = format!("w{}_{}", score.window, score.category);
                    let ratio = if score.total == 0 {
                        "NA".into()
                    } else {
                        format!("{:.3}", f64::from(score.matched) / f64::from(score.total))
                    };
                    fields.push(format!(
                        "{key}={ratio} {key}_any={}",
                        u8::from(score.matched > 0)
                    ));
                }
                scores.push(fields.join(" "));
            }
            replace_tiers(
                chat,
                Task::Cohesion,
                &[("xolp", &marks), ("xcoh", &scores)],
                &*sink,
            )?;
        }
        sink.emit(ProgressEvent::stage_injected(
            chat.source_id(),
            Task::Cohesion,
        ));
        Ok(())
    }
}
