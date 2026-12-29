//! The lossless subset. An exact compact re-encoding is required before editing.
use indexmap::IndexMap;
use serde::{Deserialize, Serialize};
pub use serde_json::Number;
pub type Point = [Number; 2];
pub type Table<T> = IndexMap<String, T>;

// Required fields come first. A semicolon separates optional fields.
macro_rules! record {
    ($name:ident, $($key:ident : $ty:ty),* $(; $($opt:ident : $oty:ty),*)?) => {
        #[derive(Serialize,Deserialize)]
        #[serde(deny_unknown_fields, rename_all="camelCase")]
        pub struct $name {
            $(pub $key:$ty,)*
            $($(#[serde(skip_serializing_if="Option::is_none")] pub $opt:Option<$oty>,)*)?
        }
    };
}
record!(Empty,);
record!(
    Plant,
    version: u8,
    name: String,
    objects: Table<Object>,
    lines: Table<Line>,
    streams: Table<Stream>,
    refs: Empty,
    sheets: Table<Table<[Number; 3]>>,
    history: [(); 0]
);
record!(
    Object,
    tag: String,
    kind: String,
    model: String,
    ports: [String; 2],
    refs: [(); 0],
    values: Empty,
    drawing: Drawing
);
record!(
    Drawing,
    tag: String,
    group: String;
    owner: String,
    name: String,
    offset: Point,
    axis: Number,
    limit: Number,
    angle: Number,
    width: Number,
    height: Number,
    state: String,
    added: bool
);
record!(
    Line,
    start: String,
    end: String,
    source_port: String,
    target_port: String,
    mode: String,
    medium: String,
    streams: [String;1];
    route: Route
);
record!(
    Route,
    via: Vec<Point>,
    start: Point,
    end: Point;
    source_name: String,
    target_name: String
);
record!(
    Stream,
    medium: String;
    drawing: Group
);
record!(
    Group,
    tag: String,
    mode: String,
    review: String
);
