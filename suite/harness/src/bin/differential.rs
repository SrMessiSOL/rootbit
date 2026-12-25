//! Run the checked portfolio in LiteSVM against an independent scalar oracle.
use litesvm::LiteSVM;
use solana_account::{Account, ReadableAccount};
use solana_address::Address;
use solana_instruction::{AccountMeta, Instruction};
use solana_instruction_error::InstructionError;
use solana_keypair::Keypair;
use solana_signer::Signer;
use solana_transaction::Transaction;
use solana_transaction_error::TransactionError;

fn main() {
    let mut args = std::env::args().skip(1);
    let dir = std::path::PathBuf::from(args.next().unwrap());
    let mut seed = args
        .next()
        .unwrap_or("240024".into())
        .parse::<u64>()
        .unwrap();
    let count = args
        .next()
        .unwrap_or("10000".into())
        .parse::<usize>()
        .unwrap();
    assert!(count >= 16);
    let mut draw = || {
        seed = seed
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        seed ^ (seed >> 32)
    };
    let mut vm = LiteSVM::new().with_sigverify(false);
    let payer = Keypair::new();
    vm.airdrop(&payer.pubkey(), 1_000_000_000).unwrap();
    let book = Address::from([51; 32]);
    let account = |owner, data| Account {
        owner,
        data,
        lamports: 10_000_000,
        rent_epoch: u64::MAX,
        ..Default::default()
    };
    let tx = |vm: &LiteSVM, program_id, accounts, data| {
        let ix = Instruction {
            program_id,
            accounts,
            data,
        };
        let mut t = Transaction::new_with_payer(&[ix], Some(&payer.pubkey()));
        t.message.recent_blockhash = vm.latest_blockhash();
        t
    };
    let ids = [Address::from([41; 32]), Address::from([42; 32])];
    for (id, file) in ids.iter().zip(["portfolio.so", "control.so"]) {
        vm.add_program(*id, &std::fs::read(dir.join(file)).unwrap())
            .unwrap();
    }
    let mut successes = 0;
    for i in 0..count {
        let mut values = [draw(), draw(), draw(), draw()];
        let mut index = (draw() % 4) as u8;
        let mut side = (draw() % 2) as u8;
        let mut amount = draw() % 501;
        let mut last = (draw() % 2) as u8;
        match i % 10 {
            0 => index = 4 + (draw() % 252) as u8,
            1 => side = 2 + (draw() % 254) as u8,
            2 => last = 2 + (draw() % 254) as u8,
            3 => amount = draw().max(501),
            4 => {
                values[index as usize] = u64::MAX;
                amount = 1;
            }
            _ => {}
        }
        let pack = |v: [u64; 4], s| {
            v.into_iter()
                .flat_map(u64::to_le_bytes)
                .chain([s])
                .collect::<Vec<u8>>()
        };
        let before = pack(values, last);
        let expected = if index < 4 && side < 2 && last < 2 && amount <= 500 {
            let j = index as usize;
            values[j].checked_add(2 * amount).map(|v| {
                values[j] = v;
                pack(values, side)
            })
        } else {
            None
        };
        successes += usize::from(expected.is_some());
        for id in ids {
            vm.set_account(book, account(id, before.clone())).unwrap();
            let data = [index, side]
                .into_iter()
                .chain(amount.to_le_bytes())
                .collect();
            let r = vm.simulate_transaction(tx(&vm, id, vec![AccountMeta::new(book, false)], data));
            assert_eq!(
                r.is_ok(),
                expected.is_some(),
                "case {i} {id}: {:?}",
                r.as_ref().err()
            );
            if let Some(want) = &expected {
                let result = r.unwrap();
                assert_eq!(
                    result
                        .post_accounts
                        .iter()
                        .find(|p| p.0 == book)
                        .unwrap()
                        .1
                        .data(),
                    want,
                    "case {i}"
                );
            }
        }
    }
    // A single failed instruction cannot distinguish instruction rollback
    // from transaction rollback. Prove the first write can commit alone.
    for id in ids {
        let mut data = vec![0; 33];
        data[16..24].copy_from_slice(&u64::MAX.to_le_bytes());
        let before = account(id, data);
        let increment = |index: u8| Instruction {
            program_id: id,
            accounts: vec![AccountMeta::new(book, false)],
            data: [index, 1].into_iter().chain(1u64.to_le_bytes()).collect(),
        };
        let signed = |instructions: &[Instruction]| {
            Transaction::new_signed_with_payer(
                instructions,
                Some(&payer.pubkey()),
                &[&payer],
                vm.latest_blockhash(),
            )
        };
        let single = signed(&[increment(0)]);
        let pair = signed(&[increment(0), increment(2)]);
        vm.set_account(book, before.clone()).unwrap();
        vm.send_transaction(single).unwrap();
        let mut updated = before.clone();
        updated.data[0] = 2;
        updated.data[32] = 1;
        assert_eq!(vm.get_account(&book).unwrap(), updated);

        vm.set_account(book, before.clone()).unwrap();
        let failure = vm.send_transaction(pair).unwrap_err();
        assert_eq!(
            failure.err,
            TransactionError::InstructionError(1, InstructionError::Custom(11))
        );
        assert_eq!(vm.get_account(&book).unwrap(), before);
    }
    let id = Address::from([43; 32]);
    vm.add_program(id, &std::fs::read(dir.join("move.so")).unwrap())
        .unwrap();
    let dest = Address::from([52; 32]);
    for key in [book, dest] {
        vm.set_account(key, account(id, 20u64.to_le_bytes().to_vec()))
            .unwrap();
    }
    for key in [dest, book] {
        let metas = vec![AccountMeta::new(book, true), AccountMeta::new(key, false)];
        let r = vm.simulate_transaction(tx(&vm, id, metas, 1u64.to_le_bytes().to_vec()));
        assert_eq!(r.is_ok(), key == dest, "account alias test");
        if let Err(failure) = r {
            assert!(format!("{:?}", failure.err).contains("Custom(2)"));
        }
    }
    println!(
        "{} successes, {} rejections per build. Distinct and duplicate account tests passed.",
        successes,
        count - successes
    );
}
