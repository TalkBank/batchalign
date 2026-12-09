//! Coreference proto types.
//!
//! !!! HAND-MIRRORED with `python/batchalign/_core/proto.py::CorefInput,
//! CorefOutput`. !!!

use crate::cache::{CacheKey, hash_serialized};
use crate::register_proto_schema;
use crate::utils::SourceId;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

/// Input: per-utterance text and (optional) speaker tags, in CHAT order.
#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
pub struct CorefInput {
    /// Identity dedupe key.
    pub source_id: SourceId,
    /// Primary CHAT language. Older callers can omit it.
    #[serde(default)]
    pub language: Option<String>,
    /// Utterance text in CHAT order.
    pub utterances: Vec<String>,
    /// Optional per-utterance speaker codes (e.g. `"CHI"`, `"MOT"`).
    #[serde(default)]
    pub speakers: Vec<String>,
}

impl CacheKey for CorefInput {
    /// Excludes `source_id`. Same utterance list + speaker tags → same key.
    fn hash(&self, hasher: &mut blake3::Hasher) {
        #[derive(Serialize)]
        struct K<'a> {
            language: &'a Option<String>,
            utterances: &'a [String],
            speakers: &'a [String],
        }
        hash_serialized(
            &K {
                language: &self.language,
                utterances: &self.utterances,
                speakers: &self.speakers,
            },
            hasher,
        );
    }
}

/// Output: per-utterance `%xcor` content strings (no `%xcor:` label), index-aligned.
#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
pub struct CorefOutput {
    /// Echoes input.
    pub source_id: SourceId,
    /// Coreference annotation lines, same length as input utterances.
    pub annotations: Vec<String>,
}

register_proto_schema!(CorefInput);
register_proto_schema!(CorefOutput);
