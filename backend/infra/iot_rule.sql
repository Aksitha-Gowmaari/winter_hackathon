-- AWS IoT SQL rule; attach a Lambda action and permission before enabling.
SELECT *, topic(2) AS sensor_id FROM 'mistmap/+/telemetry'
