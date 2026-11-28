"""Live freight orders. Reservation is derived from custody stage."""
from collections.abc import Mapping, MutableMapping
from math import isfinite
from types import MappingProxyType
import sqlite3


class FreightJobs(MutableMapping):
    columns = ('source', 'destination', 'resource', 'amount', 'stage')

    def __init__(self, store, fleet, resources):
        self.store = store
        self.db = store.connection
        self.fleet = fleet
        self.resources = resources
        self.db.executemany('INSERT OR IGNORE INTO supply_resource(id) VALUES(?)',
                            ((key,) for key in resources))

    @classmethod
    def _record(cls, row):
        job = dict(zip(cls.columns, row))
        job['reserved'] = job['amount'] if job['stage'] in ('to_source', 'loading') else 0.
        return MappingProxyType(job)

    def __len__(self):
        return self.db.execute('SELECT count(*) FROM freight_job').fetchone()[0]

    def __iter__(self):
        return (row[0] for row in self.db.execute('SELECT truck_id FROM freight_job ORDER BY rowid'))

    def __getitem__(self, vid):
        row = self.db.execute(
            'SELECT source,destination,resource,amount,stage FROM freight_job WHERE truck_id=?',
            (vid,)).fetchone()
        if row is None:
            raise KeyError(vid)
        return self._record(row)

    def items(self):
        rows = self.db.execute(
            'SELECT truck_id,source,destination,resource,amount,stage FROM freight_job ORDER BY rowid'
        ).fetchall()
        return [(row[0], self._record(row[1:])) for row in rows]

    def values(self):
        return [job for _, job in self.items()]

    def __setitem__(self, vid, job):
        vehicle = self.fleet.vehicles.get(vid)
        if vehicle is None or vehicle.kind != 'truck':
            raise ValueError('Freight job needs a known truck')
        try:
            values = tuple(job[k] for k in self.columns)
            source, destination, resource, amount, stage = values
            expected = amount if stage in ('to_source', 'loading') else 0.
            reserve = job['reserved']
            if (not isinstance(source, str) or not isinstance(destination, str)
                    or resource not in self.resources
                    or type(amount) not in (float, int) or not isfinite(amount) or amount <= 0
                    or type(reserve) not in (float, int) or reserve != expected):
                raise ValueError('Invalid freight material, amount or reservation')
            expected_cargo = amount if stage in ('outbound', 'unloading') else 0.
            if vehicle.cargo.get(resource, 0.) != expected_cargo:
                raise ValueError('Freight job and cargo disagree')
            self.db.execute(
                '''INSERT INTO freight_job(truck_id,source,destination,resource,amount,stage)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(truck_id) DO UPDATE SET
                   source=excluded.source,destination=excluded.destination,resource=excluded.resource,
                   amount=excluded.amount,stage=excluded.stage''', (vid, *values))
        except (KeyError, TypeError, OverflowError, sqlite3.IntegrityError) as error:
            raise ValueError('Invalid freight job for '+str(vid)) from error

    def __delitem__(self, vid):
        if not self.db.execute('DELETE FROM freight_job WHERE truck_id=?', (vid,)).rowcount:
            raise KeyError(vid)

    def incoming(self, site, resource):
        return self.db.execute(
            "SELECT coalesce(sum(amount),0) FROM freight_job WHERE destination=? AND resource=? AND stage!='return'",
            (site, resource)).fetchone()[0]

    def snapshot(self):
        return {vid:dict(job) for vid, job in self.items()}

    def restore(self, jobs, queues, active):
        """Validate every outstanding handling operation before accepting the checkpoint."""
        if not all(isinstance(section, Mapping) for section in (jobs, queues, active)):
            raise ValueError('Freight jobs, queues and active bays must be mappings')
        with self.store.transaction():
            self.db.execute('DELETE FROM freight_job')
            for vid, job in jobs.items():
                self[vid] = job
            handlers = {}
            for site, entries in queues.items():
                for vid, operation in entries:
                    self._validate_handler(handlers, vid, site, operation)
            for site, (vid, finish, operation) in active.items():
                if not isinstance(finish,(int,float)) or not isfinite(finish):
                    raise ValueError('Invalid freight bay completion time')
                self._validate_handler(handlers, vid, site, operation)
            for vid, job in self.items():
                if job['stage'] in ('loading', 'unloading') and vid not in handlers:
                    raise ValueError('Freight job is missing its loading bay or queue')

    def _validate_handler(self, handlers, vid, site, operation):
        if vid in handlers or vid not in self or operation not in ('load', 'unload'):
            raise ValueError('Invalid or duplicate freight handling entry')
        job = self[vid]
        loading = operation == 'load'
        if (job['stage'] != ('loading' if loading else 'unloading')
                or site != job['source' if loading else 'destination']):
            raise ValueError('Freight handling entry disagrees with job')
        handlers[vid] = site
