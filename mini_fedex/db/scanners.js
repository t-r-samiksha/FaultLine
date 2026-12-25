// The first start of the company's scanner platform: one login for the company, and one for FAULTLINE that can only read.
db = db.getSiblingDB("scanners");
db.createUser({ user: "scanner_owner", pwd: "scanner_owner", roles: [{ role: "readWrite", db: "scanners" }] });
db.createUser({ user: "faultline_reader", pwd: "reader", roles: [{ role: "read", db: "scanners" }] });
