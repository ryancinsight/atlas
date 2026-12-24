use aequitas::systems::si::quantities::{
    Dimensionless, FirstOrderRateConstant, MolarConcentration, Time, Volume, VolumetricFlowRate,
};
use eunomia::RealField;
use horae::{
    integration::{StepWorkspace, step_into, tableau::Rk4},
    time::{Instant, StepSize},
};
use panacea_core::pk::{
    brain_exposure::{BrainBarrier, BrainExposure, CompetitiveEfflux, MolarAmountRate, STATE_LEN},
    oral_exposure::{OralExposure, OralRates},
};
use tracing::info_span;

#[path = "../../ct-optical-transport/tests/support/trace.rs"]
mod trace;

const TRAJECTORIES: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../repos/panacea/crates/panacea-core/tests/fixtures/pbpk/trajectories.tsv"
));
const STEPS: i64 = 16;

fn expected(case: &str) -> [f64; 4] {
    let endpoint = TRAJECTORIES
        .lines()
        .skip(1)
        .find_map(|row| {
            let mut fields = row.split_whitespace();
            if fields.next()? == case
                && fields.next()?.parse::<i64>().ok()? == STEPS
                && fields.next()?.parse::<f64>().ok()? == 1.0
            {
                let state: [f64; 9] =
                    core::array::from_fn(|_| fields.next().unwrap().parse().unwrap());
                assert!(fields.next().is_none());
                Some(state)
            } else {
                None
            }
        })
        .unwrap();
    [endpoint[1], endpoint[3], endpoint[4], endpoint[5]]
}

fn replay<T: RealField>(case: &str, competitor: T) -> T {
    let (model, mut state, step, mut workspace, expected) = info_span!("arrange").in_scope(|| {
        let (one, zero, two) = (T::ONE, T::ZERO, T::from_integer(2));
        let oral = OralExposure::new(
            OralRates {
                absorption: FirstOrderRateConstant::from_base(zero),
                elimination: FirstOrderRateConstant::from_base(zero),
            },
            Volume::from_base(two),
            Dimensionless::from_base(one),
        )
        .unwrap();
        let efflux = CompetitiveEfflux::new(
            MolarAmountRate::from_base(T::from_integer(6)),
            MolarConcentration::from_base(one),
            MolarConcentration::from_base(competitor),
            MolarConcentration::from_base(one),
        )
        .unwrap();
        let barrier = BrainBarrier::new(VolumetricFlowRate::from_base(one), Some(efflux)).unwrap();
        let model = BrainExposure::new(
            oral,
            Volume::from_base(one),
            Dimensionless::from_base(one),
            barrier,
        )
        .unwrap();
        let step = StepSize::new(Time::from_base(one / T::from_integer(STEPS))).unwrap();
        (
            model,
            [zero, T::from_integer(5), zero, zero, one, zero],
            step,
            StepWorkspace::<T, 4>::new(STATE_LEN).unwrap(),
            expected(case),
        )
    });
    let time = info_span!("act").in_scope(|| {
        let mut time = Instant::new(Time::from_base(T::ZERO)).unwrap();
        let mut output = [T::NAN; STATE_LEN];
        for _ in 0..STEPS {
            time = step_into(&model, Rk4, time, step, &state, &mut output, &mut workspace)
                .unwrap()
                .end();
            core::mem::swap(&mut state, &mut output);
        }
        time
    });
    info_span!("assert").in_scope(|| {
        // The Panacea case derives the native roundoff envelope from the
        // same nondimensional barrier bound and conserved amount.
        let allowance = T::from_integer(1024 * STEPS + 16) * T::EPSILON;
        let report = model.observe(&state).unwrap();
        let brain = report.brain_amount.into_base();
        let plasma = report.oral.plasma_amount.into_base();
        assert_eq!(time.as_time().into_base(), T::ONE);
        assert!((plasma + brain - T::from_integer(6)).abs() <= allowance);
        for (actual, target) in [
            plasma,
            report.oral.unbound_exposure.into_base(),
            brain,
            report.unbound_exposure.into_base(),
        ]
        .into_iter()
        .zip(expected)
        {
            assert!(
                (actual - T::from_f64(target)).abs() <= allowance,
                "{case}: {actual:?} differs from {target}"
            );
        }
        brain
    })
}

fn competition<T: RealField>() {
    let control = replay::<T>("unopposed_efflux", T::ZERO);
    let competitive = replay("competitive_efflux", T::from_integer(3));
    assert!(control < T::ONE && competitive > T::ONE);
}

#[test]
fn independently_qualified_barrier_trajectories_match_the_pinned_source() {
    let _case = trace::case();
    competition::<f32>();
    competition::<f64>();
}
