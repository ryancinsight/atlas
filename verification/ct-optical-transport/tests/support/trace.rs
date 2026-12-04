use std::sync::Once;
use tracing_subscriber::fmt::format::FmtSpan;

pub fn case() -> tracing::span::EnteredSpan {
    static INIT: Once = Once::new();
    INIT.call_once(|| {
        tracing_subscriber::fmt()
            .with_span_events(FmtSpan::FULL)
            .with_test_writer()
            .without_time()
            .init();
    });
    tracing::info_span!("case", test = std::thread::current().name()).entered()
}
