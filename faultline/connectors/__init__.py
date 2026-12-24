"""The platforms FAULTLINE can read. A new one is added here."""
from .demo_courier import DemoCourierConnector
from .mini_fedex import MiniFedexConnector

CONNECTORS = {connector.name: connector for connector in (MiniFedexConnector, DemoCourierConnector)}
