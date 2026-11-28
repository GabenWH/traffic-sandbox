"""Live material balances for map assets and physical vehicles.

The world file seeds new holders. Once registered, every access uses the same
store as the rest of the local simulation. An empty holder remains registered.
"""
from collections.abc import MutableMapping
from math import isfinite
from weakref import ref

from models import ResourceInventory, Road


def ensure_resource(store, resource_id):
    """Register a resource id, including legacy custom materials on imported maps."""
    if not isinstance(resource_id, str) or not resource_id or resource_id.strip() != resource_id:
        raise ValueError("Supply resource IDs must be nonempty, normalized strings")
    store.connection.execute("INSERT OR IGNORE INTO supply_resource(id) VALUES (?)", (resource_id,))


class SupplyBalances(MutableMapping):
    """A mapping view over a single registered holder; it owns no quantity cache."""

    def __init__(self, store, kind, holder_id, vehicle=None):
        self.store = store
        self.key = (kind, holder_id)
        self.vehicle = ref(vehicle) if vehicle is not None else None

    def _changed(self):
        vehicle = self.vehicle() if self.vehicle is not None else None
        if vehicle is not None and vehicle.cargo is self:
            callback = getattr(vehicle, "_on_fleet_change", None)
            if callback is not None:
                callback(vehicle.id)

    def __getitem__(self, resource):
        row = self.store.connection.execute(
            "SELECT amount FROM supply_balance WHERE holder_kind=? AND holder_id=? AND resource_id=?",
            (*self.key, resource),
        ).fetchone()
        if row is None:
            raise KeyError(resource)
        return row[0]

    def _write(self, resource, amount):
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not isfinite(amount) or amount < 0:
            raise ValueError("Supply quantity must be finite and nonnegative")
        ensure_resource(self.store, resource)
        change = self.store.connection.execute(
            """INSERT INTO supply_balance(holder_kind, holder_id, resource_id, amount)
               VALUES (?, ?, ?, ?) ON CONFLICT(holder_kind,holder_id,resource_id)
               DO UPDATE SET amount=excluded.amount WHERE amount != excluded.amount""",
            (*self.key, resource, amount),
        )
        return change.rowcount

    def __setitem__(self, resource, amount):
        with self.store.transaction():
            if self._write(resource, amount):
                self._changed()

    def __delitem__(self, resource):
        with self.store.transaction():
            changed = self.store.connection.execute(
                "DELETE FROM supply_balance WHERE holder_kind=? AND holder_id=? AND resource_id=?",
                (*self.key, resource),
            )
            if not changed.rowcount:
                raise KeyError(resource)
            self._changed()

    def __iter__(self):
        return (row[0] for row in self.store.connection.execute(
            "SELECT resource_id FROM supply_balance WHERE holder_kind=? AND holder_id=? ORDER BY rowid",
            self.key,
        ).fetchall())

    def __len__(self):
        return self.store.connection.execute(
            "SELECT count(*) FROM supply_balance WHERE holder_kind=? AND holder_id=?", self.key
        ).fetchone()[0]

    def copy(self):
        return dict(self.store.connection.execute(
            "SELECT resource_id,amount FROM supply_balance WHERE holder_kind=? AND holder_id=? ORDER BY rowid",
            self.key,
        ))

    def items(self):
        return self.copy().items()

    def values(self):
        return self.copy().values()

    def __deepcopy__(self, memo):
        return self.copy()

    def update(self, *args, **kwargs):
        incoming = dict(*args, **kwargs)
        with self.store.transaction():
            changed = sum(self._write(key, value) for key, value in incoming.items())
            if changed:
                self._changed()

    def _clear(self):
        return self.store.connection.execute(
            "DELETE FROM supply_balance WHERE holder_kind=? AND holder_id=?", self.key
        ).rowcount

    def clear(self):
        with self.store.transaction():
            if self._clear():
                self._changed()

    def replace(self, values):
        """Preserve the live view for code which assigns a new cargo dictionary."""
        if values is self:
            return
        incoming = dict(values)
        with self.store.transaction():
            if self.copy() != incoming:
                self._clear()
                for resource, amount in incoming.items():
                    self._write(resource, amount)
                self._changed()

    def popitem(self):
        row = self.store.connection.execute(
            "SELECT resource_id,amount FROM supply_balance WHERE holder_kind=? AND holder_id=? "
            "ORDER BY rowid DESC LIMIT 1", self.key,
        ).fetchone()
        if row is None:
            raise KeyError("popitem(): mapping is empty")
        del self[row[0]]
        return tuple(row)

    def transfer_inventory_to(self, destination, resource, amount):
        """Used by ResourceInventory for both buildable storage and wrapped truck cargo."""
        target = destination.amounts
        if isinstance(target, SupplyBalances):
            if self.store is not target.store:
                raise ValueError("A supply transfer cannot cross live maps")
            if self.key == target.key:
                raise ValueError("A transfer needs distinct inventories")
        with self.store.transaction():
            _, taken = ResourceInventory(self).consume(resource, amount)
            if taken:
                destination.add(resource, taken)
            return taken

    def __ior__(self, other):
        self.update(other)
        return self


class StoredInventory(ResourceInventory):
    def __init__(self, balances):
        self._balances = balances

    @property
    def amounts(self):
        return self._balances

    @amounts.setter
    def amounts(self, values):
        self._balances.replace(values)

    def replace_live_contents(self, inventory):
        self.amounts.replace(inventory.amounts)

    def add(self, resource, amount):
        with self.amounts.store.transaction():
            super().add(resource, amount)

    def consume(self, resource, amount):
        with self.amounts.store.transaction():
            return super().consume(resource, amount)

    def produce(self, inputs, outputs, batches):
        with self.amounts.store.transaction():
            return super().produce(inputs, outputs, batches)


def _open_balances(store, kind, holder_id, seed, *, vehicle=None, replace=False):
    balances = SupplyBalances(store, kind, holder_id, vehicle)
    with store.transaction():
        created = store.connection.execute(
            """INSERT INTO supply_holder(kind,id,site_id) VALUES (?,?,?)
               ON CONFLICT(kind,id) DO NOTHING""",
            (kind, holder_id, holder_id if kind == "building" else None),
        )
        if created.rowcount or replace:
            balances.replace(seed)
    return balances


def _check_map_owner(store, buildable):
    source = buildable.inventory
    if isinstance(source, StoredInventory) and source.amounts.store is not store:
        raise ValueError(f"{type(buildable).__name__} {buildable.id!r} belongs to another live map")


def check_building_inventories(store, buildings):
    seen = set()
    for building in buildings:
        if building.id in seen:
            raise ValueError("Buildings must have unique IDs within a map")
        seen.add(building.id)
        _check_map_owner(store, building)


def _prepare_inventory(store, buildable, kind, replace=False):
    _check_map_owner(store, buildable)
    source = buildable.inventory
    if isinstance(source, StoredInventory) and source.amounts.store is store and source.amounts.key == (kind, buildable.id):
        return source
    balances = _open_balances(store, kind, buildable.id, source.amounts, replace=replace)
    return StoredInventory(balances)


def bind_inventory(store, buildable, *, replace=False):
    kind = "road" if isinstance(buildable, Road) else "building"
    view = _prepare_inventory(store, buildable, kind, replace)
    object.__setattr__(buildable, "inventory", view)
    return view


def bind_building_inventories(store, buildings):
    check_building_inventories(store, buildings)
    prepared = []
    with store.transaction():
        for building in buildings:
            view = _prepare_inventory(store, building, "building")
            if building.inventory is not view:
                prepared.append((building, view))
    for building, view in prepared:
        object.__setattr__(building, "inventory", view)


def bind_vehicle_cargo(store, vehicle):
    cargo = vehicle.cargo
    if isinstance(cargo, SupplyBalances) and cargo.store is store and cargo.key == ("vehicle", vehicle.id):
        return
    balances = _open_balances(store, "vehicle", vehicle.id, cargo, vehicle=vehicle)
    object.__setattr__(vehicle, "cargo", balances)


def sync_road_inventories(store, roads):
    """Road.split creates new objects and apportions inventory; its first child reuses the old ID."""
    previous = getattr(store, "_bound_roads", {})
    current = {road.id: ref(road) for road in roads}
    if len(current) != len(roads):
        raise ValueError("Roads must have unique IDs within a map")
    detached = []
    attached = []
    with store.transaction():
        for ident, old_ref in previous.items():
            old = old_ref()
            if old is not None and (ident not in current or current[ident]() is not old):
                detached.append((old, ResourceInventory(old.inventory.amounts.copy())))
            if ident not in current:
                store.connection.execute("DELETE FROM supply_holder WHERE kind='road' AND id=?", (ident,))
        for road in roads:
            old = previous.get(road.id)
            if old is not None and old() is road:
                continue
            view = _prepare_inventory(store, road, "road", replace=old is not None)
            attached.append((road, view))
    # Expose new views only after every holder is installed successfully.
    for road, inventory in detached:
        object.__setattr__(road, "inventory", inventory)
    for road, inventory in attached:
        object.__setattr__(road, "inventory", inventory)
    store._bound_roads = current


def detach_inventories(store, buildables):
    """Preserve the map's last state when its live SQL connection is closed."""
    for buildable in buildables:
        source = buildable.inventory
        if isinstance(source, StoredInventory) and source.amounts.store is store:
            object.__setattr__(buildable, "inventory", ResourceInventory(source.amounts.copy()))


def detach_vehicle_cargo(store, vehicles):
    from fleet_cargo import VehicleCargo
    for vehicle in vehicles:
        cargo = vehicle.cargo
        if isinstance(cargo, SupplyBalances) and cargo.store is store:
            object.__setattr__(vehicle, "cargo", VehicleCargo(cargo.copy(), vehicle))
