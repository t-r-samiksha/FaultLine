"""The platforms FAULTLINE can read. A new one is added here."""
from .bigquery import BigQueryConnector
from .dbt import DbtConnector
from .demo_courier import DemoCourierConnector
from .duck import DuckDbConnector
from .mini_fedex import MiniFedexConnector

CONNECTORS = {connector.name: connector for connector in (MiniFedexConnector, DemoCourierConnector, DbtConnector, DuckDbConnector, BigQueryConnector)}
