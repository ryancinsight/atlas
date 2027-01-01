mod burn;
mod fixture;
mod legacy;

use burn::{burn_source_reference_count, BURN_MANIFEST_DEPS};
use legacy::{
    has_any_manifest_dep, legacy_source_reference_count, ATLAS_MANIFEST_DEPS, LEGACY_MANIFEST_DEPS,
};

#[test]
fn direct_and_inherited_keys_match_exactly_once() {
    for list in [
        BURN_MANIFEST_DEPS,
        LEGACY_MANIFEST_DEPS,
        ATLAS_MANIFEST_DEPS,
    ] {
        for key in list {
            for suffix in ["", ".workspace", ".workspace.workspace", "-extra"] {
                let text = format!("  {key}{suffix} = true");
                assert_eq!(
                    has_any_manifest_dep(&text, list),
                    matches!(suffix, "" | ".workspace")
                );
                assert!(!has_any_manifest_dep(&format!("# {text}"), list));
            }
        }
    }
    assert!(has_any_manifest_dep(
        "coeus.workspace=true",
        ATLAS_MANIFEST_DEPS
    ));
    assert!(!has_any_manifest_dep(
        "coeus.workspace=true",
        LEGACY_MANIFEST_DEPS
    ));
    assert!(has_any_manifest_dep(
        "burn-ndarray = '1'",
        BURN_MANIFEST_DEPS
    ));
}

#[test]
fn count_only_direct_ndarray_when_ffi_is_exempt() {
    let text = "π numpy::ndarray::Array ndarray::Axis rayon::join numpy::ndarray::Array";
    assert_eq!(legacy_source_reference_count::<true>(text), 2);
    assert_eq!(legacy_source_reference_count::<false>(text), 4);
}

#[test]
fn burn_union_counts_each_occurrence() {
    for token in [
        "burn::",
        "burn_ndarray",
        "AutodiffBackend",
        "Shape::new",
        "GradientsParams",
        "TensorData",
        "Param<",
        "Conv1d",
        "Conv2d",
        "Conv3d",
        "BurnPINN",
        "BurnWave",
        "burn_wave_equation",
    ] {
        assert_eq!(
            burn_source_reference_count(&format!("{token} {token}")),
            2,
            "{token}"
        );
    }
    assert_eq!(burn_source_reference_count("MoiraiBackend::default()"), 0);
}
