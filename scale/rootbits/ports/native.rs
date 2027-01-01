use solana_account_info::AccountInfo;
use solana_cpi::invoke_signed;
use solana_instruction::{AccountMeta, Instruction};
use solana_program_entrypoint::entrypoint;
use solana_program_error::{ProgramError, ProgramResult};
use solana_pubkey::Pubkey;
use solana_rent::Rent;
use solana_sysvar::Sysvar;

include!("../../common.rs");
entrypoint!(process);

fn validate(pid: &Pubkey, a: &[AccountInfo], data: &[u8]) -> Checked<u8> {
    validate_native(pid, a, data[0])
}
