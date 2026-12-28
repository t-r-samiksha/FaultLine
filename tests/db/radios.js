// The radio platform of the invented ferry company: one login for the company, and one for FAULTLINE that can only read.
db = db.getSiblingDB("radios");
db.createUser({ user: "radio_owner", pwd: "radio_owner", roles: [{ role: "readWrite", db: "radios" }] });
db.createUser({ user: "faultline_reader", pwd: "reader", roles: [{ role: "read", db: "radios" }] });
