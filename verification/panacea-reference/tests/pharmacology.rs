use std::str::FromStr;

use aequitas::systems::si::quantities::{AmountOfSubstance, Frequency, Time, Volume};
use eunomia::{RealField, UnitScalar};
use panacea_core::{
    Measure,
    chembl::{ChemblEvidence, ChemblSources},
    pk::OneCompartment,
};
use tracing::info_span;

#[path = "../../ct-optical-transport/tests/support/trace.rs"]
mod trace;

const FIXTURE: ChemblSources<'_> = ChemblSources {
    status: include_str!(
        "../../../repos/panacea/crates/panacea-core/tests/fixtures/chembl37/status.json"
    ),
    activity: include_str!(
        "../../../repos/panacea/crates/panacea-core/tests/fixtures/chembl37/activity.json"
    ),
    assay: include_str!(
        "../../../repos/panacea/crates/panacea-core/tests/fixtures/chembl37/assay.json"
    ),
    target: include_str!(
        "../../../repos/panacea/crates/panacea-core/tests/fixtures/chembl37/target.json"
    ),
};

#[test]
fn evidence_preserves_source_and_units() {
    let _case = trace::case();
    evidence::<f32>();
    evidence::<f64>();
}

fn evidence<T: RealField + FromStr + UnitScalar>() {
    let expected = info_span!("arrange").in_scope(|| {
        // One nanomole per litre is 10^-6 mol per cubic metre. Eunomia 0.13
        // forms the scaled value in binary64 and rounds once into `T`, so f32
        // lands on the correctly rounded 0.0181 rather than one ulp low.
        T::from_f64(18_100.0 * 1e-6)
    });
    let archive = info_span!("act").in_scope(|| {
        let capture = ChemblEvidence::<T>::ingest(FIXTURE).unwrap();
        let mut archive = Vec::new();
        capture.write_snapshot(&mut archive).unwrap();
        String::from_utf8(archive).unwrap()
    });
    info_span!("assert").in_scope(|| {
        let observation = ChemblEvidence::<T>::read_snapshot(&archive).unwrap();
        assert_eq!(observation.provenance().activity_id.get(), 2697089);
        assert_eq!(observation.provenance().potential_duplicate, Some(true));
        assert_eq!(observation.affinity().measure, Measure::Ki);
        let observed = observation
            .affinity()
            .concentration
            .reference_value()
            .into_base();
        // Replay must preserve the single native-precision rounding of the fixture conversion.
        assert_eq!(observed, expected, "concentration in mol/m³");
        assert_eq!(observation.source_json().activity, FIXTURE.activity.trim());
    });
}

#[test]
fn tracer_half_lives_preserve_mass_and_concentration() {
    let _case = trace::case();
    tracer::<f32>();
    tracer::<f64>();
}

fn tracer<T: RealField>() {
    let (model, initial) = info_span!("arrange").in_scope(|| {
        let initial = T::from_integer(6);
        let model = OneCompartment::new(
            AmountOfSubstance::from_base(initial),
            Volume::from_base(T::from_integer(3)),
            Frequency::from_base(T::from_integer(2).ln()),
        )
        .unwrap();
        (model, initial)
    });
    let state =
        info_span!("act").in_scope(|| model.at(Time::from_base(T::from_integer(2))).unwrap());
    info_span!("assert").in_scope(|| {
        let remaining = state.remaining.into_base();
        let eliminated = state.eliminated.into_base();
        let concentration = state.concentration.into_base();
        // At two half-lives one quarter remains. Four epsilons bound the
        // rounded rate, exponential, amount product, and volume division.
        let bound = T::from_integer(4) * T::EPSILON;
        assert!((remaining - T::from_f64(1.5)).abs() <= bound * T::from_f64(1.5));
        assert!((concentration - T::from_f64(0.5)).abs() <= bound * T::from_f64(0.5));
        assert!((eliminated + remaining - initial).abs() <= bound * initial);
    });
}
