import time
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from agent_iam.config import Settings
from agent_iam.db import make_engine

engine = make_engine(Settings().database_url)
for attempt in range(60):
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        break
    except OperationalError:
        if attempt == 59:
            raise
        time.sleep(1)
engine.dispose()
