require pool.version == 1
require pool.initialized == 1
require pool.curve == 0
require pool.bump == bump_of(authority)
require pool.tokenprogram == spl.key
