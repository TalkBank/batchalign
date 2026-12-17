//! Local lexical cohesion over adjacent CHAT utterances.
use crate::cache::{CacheKey, hash_serialized};
use crate::register_proto_schema;
use crate::utils::SourceId;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
pub struct CohesionInput {
    pub source_id: SourceId,
    pub language: Option<String>,
    pub utterances: Vec<String>,
}

impl CacheKey for CohesionInput {
    fn hash(&self, hasher: &mut blake3::Hasher) {
        hash_serialized(&(&self.language, &self.utterances), hasher);
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
pub struct CohesionScore {
    /// Number of utterances in the window, including the current one.
    pub window: u8,
    pub category: String,
    pub matched: u32,
    /// Distinct source lemmas, or one segment for synonym counts.
    pub total: u32,
    /// Distinct source lemmas contributing to the numerator.
    #[serde(default)]
    pub matched_lemmas: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
pub struct CohesionRow {
    /// Local lexical overlap group per input word. A null slot has no match.
    pub markers: Vec<Option<u32>>,
    pub scores: Vec<CohesionScore>,
    /// Content lemmas, including those with no overlap.
    #[serde(default)]
    pub concepts: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
pub struct CohesionOutput {
    pub source_id: SourceId,
    pub rows: Vec<CohesionRow>,
}

register_proto_schema!(CohesionInput);
register_proto_schema!(CohesionOutput);
register_proto_schema!(CohesionRow);
register_proto_schema!(CohesionScore);
