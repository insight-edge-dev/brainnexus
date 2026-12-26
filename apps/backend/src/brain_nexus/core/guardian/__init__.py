"""The Guardian (Mission 45, T20 to T28; sandbox, pre-T00): measured from real sources, stored, shown, alerting. Migration 0069.

``alerts``       the one place that stores alerts, removes duplicates, sets severity and gives them to the notifications
``inventory``    what ends or must be renewed, with owner, date and proof; what ran out blocks what depends on it
``destinations`` checks of approved links; the publish gate refuses an unhealthy or unchecked one
``runway``       stated balances against recorded use
``provider_errors``  recorded provider errors by class, with what the system did
``backups``      the newest backup and restore check, read from what the backup scripts write
``connections``  sign-ins and keys that end soon or whose renewal failed
``capacity``     memory, disk, queue, workers, and automations that should have run and did not
``incidents``    an incident with its scope, repair and the closing by a second person
``receivers``    where alerts go besides the application
``checks``       one pass over all of them, started by a Temporal schedule

A value nobody could read is ``unknown``: it is never shown as good and never closes an alert.
"""

SYSTEM = "system:guardian"
