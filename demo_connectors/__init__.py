"""The connectors of our two demo companies. They are not part of FAULTLINE: it loads them by name, like the connector of any company."""

CONNECTORS = {
    "mini_fedex": "demo_connectors.mini_fedex:MiniFedexConnector",
    "demo_courier": "demo_connectors.demo_courier:DemoCourierConnector",
    "mini_fedex_dbt": "demo_connectors.mini_fedex_dbt:MiniFedexDbtConnector",
    "mini_fedex_duckdb": "demo_connectors.mini_fedex_duckdb:MiniFedexDuckDbConnector",
}
