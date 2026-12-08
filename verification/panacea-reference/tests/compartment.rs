use aequitas::systems::si::quantities::{Time, Volume, VolumetricFlowRate};
use eunomia::RealField;
use horae::{
    integration::{StepWorkspace, step_into, tableau::Euler},
    system::ExplicitSystem,
    time::{Instant, StepSize},
};
use panacea_core::pk::compartment::{
    Compartment, CompartmentIndex, CompartmentSystem, SoluteTransfer,
};
use tracing::info_span;

#[path = "../../ct-optical-transport/tests/support/trace.rs"]
mod trace;

fn open_transport<T: RealField>() {
    let (compartments, transfers, time, step, initial) = info_span!("arrange").in_scope(|| {
        let two = T::from_integer(2);
        let from = CompartmentIndex::new(0).unwrap();
        let to = CompartmentIndex::new(1).unwrap();
        let compartments = [two, two + two].map(|volume| Compartment {
            volume: Volume::from_base(volume),
            reactions: None,
        });
        let transfers = [
            SoluteTransfer {
                source: from,
                destination: Some(to),
                species: 0,
                clearance: VolumetricFlowRate::from_base(two),
            },
            SoluteTransfer {
                source: to,
                destination: None,
                species: 0,
                clearance: VolumetricFlowRate::from_base(T::ONE),
            },
        ];
        let time = Instant::new(Time::from_base(two)).unwrap();
        let step = StepSize::new(Time::from_base(T::ONE / two)).unwrap();
        (compartments, transfers, time, step, [two + two, two])
    });
    let (rates, next, end) = info_span!("act").in_scope(|| {
        let system = CompartmentSystem::<T>::new(1, &compartments, &transfers).unwrap();
        let mut rates = [T::NAN; 2];
        system.evaluate(time, &initial, &mut rates).unwrap();
        let mut workspace = StepWorkspace::<T, 1>::new(initial.len()).unwrap();
        let mut next = [T::NAN; 2];
        let report = step_into(
            &system,
            Euler,
            time,
            step,
            &initial,
            &mut next,
            &mut workspace,
        )
        .unwrap();
        (rates, next, report.end())
    });
    info_span!("assert").in_scope(|| {
        // Eight mol/s leave the first compartment. The second receives all
        // eight and loses two to the sink. In half a second one mol leaves
        // the system. The integer and dyadic operations here are exact.
        let two = T::from_integer(2);
        let four = T::from_integer(4);
        assert_eq!(rates, [-four, T::from_integer(6) / four]);
        assert_eq!(next, [two, T::from_integer(11) / four]);
        assert_eq!(two * next[0] + four * next[1], T::from_integer(15));
        assert_eq!(*end.as_time().as_base(), T::from_integer(5) / two);
    });
}

#[test]
fn horae_step_accounts_for_external_loss() {
    let _case = trace::case();
    open_transport::<f32>();
    open_transport::<f64>();
}
