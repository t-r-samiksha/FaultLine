-- The first start of the booking system. The company's login is made by the image. This one is for FAULTLINE and can only read.
CREATE USER 'faultline_reader'@'%' IDENTIFIED BY 'reader';
GRANT SELECT ON bookings.* TO 'faultline_reader'@'%';
