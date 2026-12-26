// SPDX-License-Identifier: BSD-2-Clause
use super::pipe::Caller;
use super::socketpair::{Error, Io, Pair};
const A: Caller = Caller::Participant {
    slot: 1,
    generation: 7,
};
const B: Caller = Caller::Participant {
    slot: 2,
    generation: 9,
};
const FOREIGN: Caller = Caller::Participant {
    slot: 1,
    generation: 8,
};

#[test]
fn immediate_nonblocking_and_shared_status() {
    let mut p = Pair::new(1);
    let [a, b] = p.connect([A, B]).unwrap();
    assert_eq!(p.read(A, a, &mut [0; 8]), Err(Error::Again));
    let alias = p.duplicate(A, a).unwrap();
    p.set_nonblocking(A, alias, false).unwrap();
    assert_eq!(p.nonblocking(A, a), Ok(false));
    assert_eq!(p.read(A, a, &mut [0; 8]), Ok(Io::Wait));
    p.set_nonblocking(A, a, true).unwrap();
    assert_eq!(p.nonblocking(A, alias), Ok(true));
    assert_eq!(p.write(B, b, b"hello"), Ok(Io::Ready(5)));
    let mut bytes = [0; 8];
    assert_eq!(p.read(A, alias, &mut bytes), Ok(Io::Ready(5)));
    assert_eq!(&bytes[..5], b"hello");
}

#[test]
fn partial_ordered_exchange_pressure_and_directions() {
    let mut p = Pair::new(2);
    let [a, b] = p.connect([A, B]).unwrap();
    for (writer, w, reader, r) in [(A, a, B, b), (B, b, A, a)] {
        let input: [u8; 79] = core::array::from_fn(|i| i as u8);
        let mut sent = 0;
        let mut received = 0;
        let mut pressured = false;
        while received < input.len() {
            while sent < input.len() {
                match p.write(writer, w, &input[sent..]) {
                    Ok(Io::Ready(n)) => {
                        assert!(n > 0 && n <= 16);
                        sent += n;
                    }
                    Err(Error::Again) => {
                        pressured = true;
                        break;
                    }
                    other => panic!("{other:?}"),
                }
            }
            let mut bytes = [0; 7];
            let Ok(Io::Ready(n)) = p.read(reader, r, &mut bytes) else {
                panic!("read progress")
            };
            assert_eq!(&bytes[..n], &input[received..received + n]);
            received += n;
        }
        assert!(pressured);
        assert_eq!(sent, input.len());
    }
}

#[test]
fn authority_alias_close_peer_loss_and_replacement() {
    let mut p = Pair::new(3);
    let mut other = Pair::new(4);
    let [a, b] = p.connect([A, B]).unwrap();
    let [oa, _] = other.connect([A, B]).unwrap();
    let before = p.clone();
    assert_eq!(p.write(FOREIGN, a, b"x"), Err(Error::Access));
    assert_eq!(p.read(B, a, &mut [0; 4]), Err(Error::Access));
    assert_eq!(p.close(A, oa), Err(Error::Access));
    assert_eq!(p, before);
    let alias = p.duplicate(A, a).unwrap();
    p.close(A, a).unwrap();
    assert_eq!(p.write(B, b, b"abc"), Ok(Io::Ready(3)));
    p.close(B, b).unwrap();
    let mut bytes = [0; 16];
    assert_eq!(p.read(A, alias, &mut bytes), Ok(Io::Ready(3)));
    assert_eq!(&bytes[..3], b"abc");
    assert_eq!(p.read(A, alias, &mut bytes), Ok(Io::Ready(0)));
    assert_eq!(p.write(A, alias, b"x"), Err(Error::Pipe));
    p.close(A, alias).unwrap();
    assert!(p.is_clean());
    let [fresh, _] = p.connect([A, B]).unwrap();
    assert_eq!(p.write(A, a, b"x"), Err(Error::Access));
    assert_eq!(p.write(A, alias, b"x"), Err(Error::Access));
    assert_eq!(p.write(A, fresh, b"ok"), Ok(Io::Ready(2)));
    p.close_caller(A);
    p.close_caller(B);
    assert!(p.is_clean());
}

#[test]
fn reference_capacity_zero_length_and_busy_create() {
    let mut p = Pair::new(5);
    let [a, b] = p.connect([A, B]).unwrap();
    assert_eq!(p.connect([A, B]), Err(Error::Busy));
    let x = p.duplicate(A, a).unwrap();
    let _y = p.duplicate(A, a).unwrap();
    assert_eq!(p.duplicate(A, a), Err(Error::Full));
    assert_eq!(p.read(A, a, &mut []), Ok(Io::Ready(0)));
    assert_eq!(p.write(B, b, &[]), Ok(Io::Ready(0)));
    p.close(A, x).unwrap();
    let z = p.duplicate(A, a).unwrap();
    assert_eq!(p.write(A, x, b"x"), Err(Error::Access));
    assert_eq!(p.write(A, z, b"z"), Ok(Io::Ready(1)));
}

#[test]
fn blocked_and_denied_calls_leave_buffers_and_queues_unchanged() {
    let mut p = Pair::new(7);
    let [a, b] = p.connect([A, B]).unwrap();
    let mut output = [0xa5; 16];
    let before = p.clone();
    assert_eq!(p.read(A, a, &mut output), Err(Error::Again));
    assert_eq!(output, [0xa5; 16]);
    assert_eq!(p, before);
    assert_eq!(p.read(FOREIGN, a, &mut output), Err(Error::Access));
    assert_eq!(output, [0xa5; 16]);
    assert_eq!(p, before);
    assert_eq!(p.write(A, a, &[1; 32]), Ok(Io::Ready(16)));
    assert_eq!(p.write(A, a, &[2; 32]), Ok(Io::Ready(16)));
    let alias = p.duplicate(A, a).unwrap();
    p.set_nonblocking(A, alias, false).unwrap();
    let before = p.clone();
    assert_eq!(p.write(A, a, b"x"), Ok(Io::Wait));
    assert_eq!(p, before);
    assert_eq!(p.nonblocking(B, b), Ok(true));
    p.close_caller(A);
    assert_eq!(p.read(B, b, &mut output), Ok(Io::Ready(16)));
    assert_eq!(output, [1; 16]);
    assert_eq!(p.read(B, b, &mut output), Ok(Io::Ready(16)));
    assert_eq!(output, [2; 16]);
    assert_eq!(p.read(B, b, &mut output), Ok(Io::Ready(0)));
}
