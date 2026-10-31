"""Make the stock-movement ledger append-only in the database itself.

Django cannot express triggers, so this is raw SQL (decision D19), written as a reversible
RunSQL. With it, no code path (a bug, the Django shell, a hand-written SQL statement) can
change or remove history: an UPDATE or DELETE on inventory_stockmovement raises an error and
rolls back the statement.

TRUNCATE is deliberately not blocked: it needs table-level privileges that application code
does not use, and the test suite empties tables with it between transactional tests.
"""

from django.db import migrations

CREATE_SQL = """
CREATE FUNCTION inventory_stockmovement_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'inventory_stockmovement is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE TRIGGER inventory_stockmovement_append_only
BEFORE UPDATE OR DELETE ON inventory_stockmovement
FOR EACH ROW EXECUTE FUNCTION inventory_stockmovement_append_only();
"""

DROP_SQL = """
DROP TRIGGER inventory_stockmovement_append_only ON inventory_stockmovement;
DROP FUNCTION inventory_stockmovement_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(sql=CREATE_SQL, reverse_sql=DROP_SQL),
    ]
