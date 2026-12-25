from .adapter import generate

HEADER = """program consent
error BadAction = 211
error MissingConsent = 212
error Unauthorized = 213
account counter mut owned controller:pubkey delegate:pubkey enabled:u8 value:u64
account controller
account delegate"""

OPS = {
    "grant": (0, ["controller", "delegate"], """
        require counter.controller == controller.key else Unauthorized
        counter.delegate = delegate.key
        counter.enabled = 1"""),
    "revoke": (1, ["controller"], """
        require counter.controller == controller.key else Unauthorized
        counter.enabled = 0"""),
    "increment": (2, ["delegate"], """
        require counter.enabled == 1 else Unauthorized
        require counter.delegate == delegate.key else Unauthorized
        counter.value = counter.value + 1"""),
}


def consent():
    return generate(HEADER, {}, OPS)


if __name__ == "__main__":
    import sys
    from .adapter import emit
    emit(sys.argv[1], *consent())
