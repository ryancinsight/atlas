use aequitas::systems::si::quantities::{
    Dimensionless, FirstOrderRateConstant, MolarConcentration, Time, Volume, VolumetricFlowRate,
};
use eunomia::RealField;
use horae::{
    integration::{StepWorkspace, step_into, tableau::Euler},
    time::{Instant, StepSize},
};
use panacea_core::pk::{
    brain_exposure::{BrainBarrier, BrainExposure, CompetitiveEfflux, MolarAmountRate, STATE_LEN},
    oral_exposure::{OralExposure, OralRates},
};
use tracing::info_span;

#[path = "../../ct-optical-transport/tests/support/trace.rs"]
mod trace;

fn competitive_step<T: RealField>() {
    let (oral, initial, half, zero, one) = info_span!("arrange").in_scope(|| {
        let (zero, one) = (T::ZERO, T::ONE);
        let half = one / T::from_integer(2);
        let oral = OralExposure::new(
            OralRates {
                absorption: FirstOrderRateConstant::from_base(zero),
                elimination: FirstOrderRateConstant::from_base(zero),
            },
            Volume::from_base(T::from_integer(3)),
            Dimensionless::from_base(half),
        )
        .unwrap();
        (
            oral,
            [
                zero,
                T::from_integer(6),
                zero,
                zero,
                T::from_integer(4),
                zero,
            ],
            half,
            zero,
            one,
        )
    });
    let half_second = Time::from_base(half);
    let time = Instant::new(Time::from_base(zero)).unwrap();
    let step = StepSize::new(half_second).unwrap();
    let mut workspace = StepWorkspace::<T, 1>::new(STATE_LEN).unwrap();
    // Both free concentrations start at 1 mol/m³, so passive transfer is
    // zero. The two efflux fractions are 1/2 and 1/3 of a 6 mol/s capacity.
    for (competitor, flux) in [(zero, T::from_integer(3)), (one, T::from_integer(2))] {
        let (next, report, end) = info_span!("act").in_scope(|| {
            let efflux = CompetitiveEfflux::new(
                MolarAmountRate::from_base(T::from_integer(6)),
                MolarConcentration::from_base(one),
                MolarConcentration::from_base(competitor),
                MolarConcentration::from_base(one),
            )
            .unwrap();
            let barrier = BrainBarrier::new(
                VolumetricFlowRate::from_base(T::from_integer(2)),
                Some(efflux),
            )
            .unwrap();
            let model = BrainExposure::new(
                oral,
                Volume::from_base(T::from_integer(2)),
                Dimensionless::from_base(half),
                barrier,
            )
            .unwrap();
            let mut next = [T::NAN; STATE_LEN];
            let report = step_into(
                &model,
                Euler,
                time,
                step,
                &initial,
                &mut next,
                &mut workspace,
            )
            .unwrap();
            (next, model.observe(&next).unwrap(), report.end())
        });
        info_span!("assert").in_scope(|| {
            let transfer = flux * half;
            assert_eq!(next[1], initial[1] + transfer);
            assert_eq!(report.brain_amount.into_base(), initial[4] - transfer);
            assert_eq!(next[1] + next[4], initial[1] + initial[4]);
            assert_eq!(
                report.unbound_brain.into_base(),
                next[4] / T::from_integer(4)
            );
            let exposure = MolarConcentration::from_base(one) * half_second;
            assert_eq!(report.unbound_exposure, exposure);
            assert_eq!(report.oral.unbound_exposure, exposure);
            assert_eq!(*end.as_time(), half_second);
        });
    }
}

#[test]
fn competitive_efflux_changes_brain_retention_and_preserves_tracer() {
    let _case = trace::case();
    competitive_step::<f32>();
    competitive_step::<f64>();
}
