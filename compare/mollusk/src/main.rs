use mollusk_svm::{program::loader_keys::LOADER_V3, result::ProgramResult, Mollusk};
use solana_account::Account;
use solana_instruction::{AccountMeta, Instruction};
use solana_pubkey::Pubkey;
use std::{
    env, fs,
    io::{self, BufRead},
};

fn main() {
    let path = env::args_os().nth(1).expect("ELF path");
    let elf = fs::read(path).unwrap();
    let pid = Pubkey::new_from_array([42; 32]);
    let key = Pubkey::new_from_array([17; 32]);
    let mut vm = Mollusk::default();
    vm.add_program_with_loader_and_elf(&pid, &LOADER_V3, &elf);
    let mut cases = 0;
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        let fields: Vec<_> = line.split_whitespace().collect();
        let [wide, op, x, y, z, value, expected, code]: [u64; 8] = fields
            .iter()
            .map(|s| s.parse().unwrap())
            .collect::<Vec<_>>()
            .try_into()
            .unwrap();
        assert!(wide <= 1);
        let mut data = vec![1];
        if wide == 1 {
            data.resize(8, 0);
        }
        for n in [op, x, y, z] {
            data.extend(n.to_le_bytes());
        }
        let ix = Instruction::new_with_bytes(pid, &data, vec![AccountMeta::new(key, wide == 1)]);
        let state = |n: u64| Account {
            lamports: 10_000_000,
            data: [42u64.to_le_bytes(), n.to_le_bytes()].concat(),
            owner: pid,
            executable: false,
            rent_epoch: 0,
        };
        let result = vm.process_instruction(&ix, &[(key, state(value))]);
        match result.program_result {
            ProgramResult::Success => assert_eq!(code, 0),
            ProgramResult::Failure(ref error) => {
                assert_ne!(code, 0);
                assert_eq!(u64::from(error.clone()), code);
            }
            ref other => panic!("unexpected VM result {other:?}"),
        }
        assert_eq!(result.get_account(&key), Some(&state(expected)));
        cases += 1;
    }
    assert_eq!(cases, 29);
}
