//! `CorefTaskRunner` — adds a `%xcor:` coreference tier per utterance.

use super::discourse::{collect_inputs, replace_tiers};
use crate::base::BAValue;
use crate::base::ProgressEvent;
use crate::base::ProgressSink;
use crate::base::Task;
use crate::base::TaskInput;
use crate::base::{Dispatcher, TaskRunner};
use crate::proto::coref::{CorefInput, CorefOutput};
use crate::utils::{BAError, BAResult};
use async_trait::async_trait;

pub struct CorefTaskRunner;

#[async_trait]
impl TaskRunner for CorefTaskRunner {
    const TASK: Task = Task::Coref;

    async fn apply(
        &self,
        value: &mut BAValue,
        dispatcher: &dyn Dispatcher,
        sink: std::sync::Arc<dyn ProgressSink>,
    ) -> BAResult<()> {
        let chat = match value {
            BAValue::Chat(c) => c,
            BAValue::Failed { .. } => return Ok(()),
            other => {
                return Err(BAError::Internal(format!(
                    "CorefTaskRunner: expected BAValue::Chat, got {}",
                    other.kind()
                )));
            }
        };

        sink.emit(ProgressEvent::stage_started(chat.source_id(), Task::Coref));

        let (utterances, speakers) = collect_inputs(chat);
        if utterances.is_empty() {
            sink.emit(ProgressEvent::stage_injected(chat.source_id(), Task::Coref));
            return Ok(());
        }

        let input = CorefInput {
            source_id: chat.source_id().clone(),
            language: chat.primary_language(),
            utterances,
            speakers,
        };

        let output_raw = dispatcher.dispatch(TaskInput::Coref(input)).await?;
        let output: CorefOutput = output_raw.try_into()?;

        replace_tiers(chat, Task::Coref, &[("xcor", &output.annotations)], &*sink)?;

        sink.emit(ProgressEvent::stage_injected(chat.source_id(), Task::Coref));
        Ok(())
    }
}
