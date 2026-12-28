-- The timetable system of the invented ferry company. The company's login is made by the image. This one is for FAULTLINE and can only read.
CREATE USER 'faultline_reader'@'%' IDENTIFIED BY 'reader';
GRANT SELECT ON timetable.* TO 'faultline_reader'@'%';
