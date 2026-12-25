from .actions import Access, Action, Param, Role

SHOP = "manager:pubkey stock:u64 price:u64"
ORDER = "buyer:pubkey shop_key:pubkey units:u64 total:u64 phase:u8"
shop = Role("shop", layout=SHOP)
inventory = Role("shop", Access.WRITE, layout=SHOP)
order = Role("order", Access.WRITE, layout=ORDER)
manager = Role("manager", signer=True)
buyer = Role("buyer", signer=True)
quantity = (Param("units", "u64"),)
actions = (
    Action("reserve", 10, (inventory, order, buyer), quantity, """
        require order.buyer == buyer.key else 220
        require order.phase == 0 else 221
        require units > 0 else 222
        shop.stock = shop.stock - units
        order.shop_key = shop.key
        order.units = units
        order.total = shop.price * units
        order.phase = 1"""),
    Action("approve", 11, (shop, order, manager), quantity, """
        require shop.manager == manager.key else 220
        require order.shop_key == shop.key else 223
        require order.phase == 1 else 221
        require order.units == units else 222
        order.phase = 2"""),
    Action("cancel", 12, (inventory, order, buyer), quantity, """
        require order.buyer == buyer.key else 220
        require order.shop_key == shop.key else 223
        require order.phase == 1 else 221
        require order.units == units else 222
        shop.stock = shop.stock + units
        order.units = 0
        order.total = 0
        order.phase = 3"""),
    Action("deliver", 13, (shop, order, manager), quantity, """
        require shop.manager == manager.key else 220
        require order.shop_key == shop.key else 223
        require order.phase == 2 else 221
        require order.units == units else 222
        order.phase = 4"""),
    Action("inspect", 14, (Role("order", layout=ORDER),), (Param("phase", "u8"),),
           "require order.phase == phase else 221"),
)
