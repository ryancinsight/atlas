use aequitas::systems::si::quantities::{
    Dimensionless, FirstOrderRateConstant, MolarConcentration, Time, Volume, VolumetricFlowRate,
};
use eunomia::RealField;
use horae::{
    integration::{StepWorkspace, step_into, tableau::Euler},
    time::{Instant, StepSize},
};
use panacea_core::pk::{
    brain_exposure::{BrainBarrier, BrainExposure},
    metabolite_accounting::{MetaboliteAccounting, STATE_LEN},
    oral_exposure::{OralExposure, OralRates},
};
use tracing::info_span;

#[path = "../../ct-optical-transport/tests/support/trace.rs"]
mod trace;

fn joint_ledger<T: RealField>() {
    let (system, state, start, step) = info_span!("arrange").in_scope(|| {
        let (zero, one, two, four) = (T::ZERO, T::ONE, T::from_integer(2), T::from_integer(4));
        let half = one / two;
        let oral = OralExposure::new(
            OralRates {
                absorption: FirstOrderRateConstant::from_base(zero),
                elimination: FirstOrderRateConstant::from_base(half),
            },
            Volume::from_base(two),
            Dimensionless::from_base(one),
        )
        .unwrap();
        let parent = BrainExposure::new(
            oral,
            Volume::from_base(one),
            Dimensionless::from_base(one),
            BrainBarrier::new(VolumetricFlowRate::from_base(zero), None).unwrap(),
        )
        .unwrap();
        let system = MetaboliteAccounting::new(
            parent,
            Dimensionless::from_base(one / four),
            FirstOrderRateConstant::from_base(one),
            Volume::from_base(four),
            Dimensionless::from_base(half),
        )
        .unwrap();
        let start = Instant::new(Time::from_base(zero)).unwrap();
        let step = StepSize::new(Time::from_base(half)).unwrap();
        (
            system,
            [zero, four, zero, zero, zero, zero, one, zero, zero],
            start,
            step,
        )
    });
    let (report, end) = info_span!("act").in_scope(|| {
        let mut workspace = StepWorkspace::<T, 1>::new(STATE_LEN).unwrap();
        let mut next = [T::NAN; STATE_LEN];
        let report = step_into(
            &system,
            Euler,
            start,
            step,
            &state,
            &mut next,
            &mut workspace,
        )
        .unwrap();
        (system.observe(&next).unwrap(), report.end())
    });
    info_span!("assert").in_scope(|| {
        // In half a second the parent loses one mol. One quarter of it
        // forms metabolite, which also loses a half mol to its own sink.
        // Initial unbound metabolite concentration is 1/8 mol/m³.
        let (one, three, four, eight) = (
            T::ONE,
            T::from_integer(3),
            T::from_integer(4),
            T::from_integer(8),
        );
        let parent = report.parent.oral.plasma_amount.into_base();
        let unconverted = report.unconverted_parent.into_base();
        let metabolite = report.metabolite_amount.into_base();
        let eliminated = report.eliminated_metabolite.into_base();
        assert_eq!(parent, three);
        assert_eq!(report.parent.oral.eliminated_amount.into_base(), one);
        assert_eq!(unconverted, three / four);
        assert_eq!(metabolite, three / four);
        assert_eq!(eliminated, one / T::from_integer(2));
        assert_eq!(
            parent + unconverted + metabolite + eliminated,
            T::from_integer(5)
        );
        assert_eq!(report.unbound_metabolite.into_base(), metabolite / eight);
        assert_eq!(
            report.unbound_exposure,
            MolarConcentration::from_base(one / eight) * *step.as_time()
        );
        assert_eq!(end.as_time(), step.as_time());
    });
}

#[test]
fn parent_removal_and_metabolite_clearance_close_the_typed_ledger() {
    let _case = trace::case();
    joint_ledger::<f32>();
    joint_ledger::<f64>();
}
