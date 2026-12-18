
"""
MistMap - IoT Sensor Anomaly Detection

Combines:
1. StandardScaler
2. Isolation Forest
3. Robust statistical outlier detection

Designed to identify unusual weather and IoT sensor readings.
"""

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


class SensorAnomalyDetector:

    def __init__(self, contamination=0.05, random_state=42):

        if not 0 < contamination < 0.5:
            raise ValueError(
                "Contamination must be between 0 and 0.5."
            )

        self.model = Pipeline([
            ("scaler", StandardScaler()),
            ("isolation_forest", IsolationForest(
                contamination=contamination,
                random_state=random_state,
                n_estimators=100
            ))
        ])

        self.feature_names = [
            "temperature_c",
            "humidity_pct",
            "wind_speed_mps",
            "pressure_hpa",
            "pm25_ug_m3"
        ]

        self.is_trained = False
        self.median = None
        self.robust_scale = None

    def _convert_and_validate(self, readings):

        try:
            data = np.asarray(readings, dtype=float)
        except (TypeError, ValueError):
            raise ValueError(
                "Sensor readings must contain valid numbers."
            )

        if data.ndim == 1:
            data = data.reshape(1, -1)

        if data.ndim != 2 or data.shape[1] != 5:
            raise ValueError(
                "Input must contain exactly 5 columns: "
                "temperature, humidity, wind, pressure and PM2.5."
            )

        if not np.isfinite(data).all():
            raise ValueError(
                "Sensor readings must be finite."
            )

        if np.any((data[:, 1] < 0) | (data[:, 1] > 100)):
            raise ValueError(
                "Humidity must be between 0 and 100."
            )

        if np.any(data[:, 2] < 0):
            raise ValueError(
                "Wind speed cannot be negative."
            )

        if np.any(data[:, 3] <= 0):
            raise ValueError(
                "Pressure must be greater than zero."
            )

        if np.any(data[:, 4] < 0):
            raise ValueError(
                "PM2.5 cannot be negative."
            )

        return data

    def validate_data(self, readings):

        data = self._convert_and_validate(readings)

        if data.shape[0] < 10:
            raise ValueError(
                "At least 10 readings are required for training."
            )

        return data

    def fit(self, readings):

        data = self.validate_data(readings)

        # Train Isolation Forest with scaled features.
        self.model.fit(data)

        # Calculate robust statistics from training readings.
        self.median = np.median(data, axis=0)

        mad = np.median(
            np.abs(data - self.median),
            axis=0
        )

        # Convert MAD into a robust scale estimate.
        self.robust_scale = 1.4826 * mad

        # Fall back to standard deviation if MAD is zero.
        standard_deviation = np.std(data, axis=0)

        self.robust_scale = np.where(
            self.robust_scale > 1e-9,
            self.robust_scale,
            standard_deviation
        )

        # Prevent division by zero for constant features.
        self.robust_scale = np.where(
            self.robust_scale > 1e-9,
            self.robust_scale,
            1.0
        )

        self.is_trained = True

        return self

    def predict(self, readings):

        if not self.is_trained:
            raise RuntimeError(
                "Train the anomaly detector before prediction."
            )

        data = self._convert_and_validate(readings)

        # Isolation Forest predictions.
        predictions = self.model.predict(data)
        scores = self.model.decision_function(data)

        # Robust statistical outlier detection.
        robust_z_scores = np.abs(
            (data - self.median) / self.robust_scale
        )

        results = []

        for i, prediction in enumerate(predictions):

            statistical_anomaly = bool(
                np.any(robust_z_scores[i] > 6.0)
            )

            isolation_anomaly = prediction == -1

            is_anomaly = (
                isolation_anomaly or statistical_anomaly
            )

            results.append({
                "status": (
                    "ANOMALY" if is_anomaly else "NORMAL"
                ),
                "anomaly_score": round(
                    float(scores[i]), 4
                ),
                "detection_method": (
                    "ISOLATION_FOREST_AND_STATISTICS"
                    if isolation_anomaly and statistical_anomaly
                    else "STATISTICAL_OUTLIER"
                    if statistical_anomaly
                    else "ISOLATION_FOREST"
                    if isolation_anomaly
                    else "NORMAL"
                )
            })

        return results


if __name__ == "__main__":

    # Simulated normal sensor readings for demonstration.
    normal_data = np.array([
        [8.0, 90, 1.2, 1012, 35],
        [8.2, 91, 1.0, 1011, 38],
        [7.8, 89, 1.3, 1013, 32],
        [8.1, 92, 0.9, 1012, 40],
        [7.9, 90, 1.1, 1011, 36],
        [8.3, 93, 0.8, 1010, 42],
        [7.7, 88, 1.4, 1014, 30],
        [8.0, 91, 1.0, 1012, 37],
        [8.2, 90, 1.2, 1013, 34],
        [7.9, 92, 0.9, 1011, 39],
        [8.1, 89, 1.1, 1012, 33],
        [8.0, 90, 1.3, 1010, 41],
        [7.8, 91, 1.0, 1014, 35],
        [8.3, 88, 1.2, 1012, 38],
        [7.9, 93, 0.8, 1011, 36],
        [8.1, 90, 1.1, 1013, 34],
        [8.0, 92, 1.0, 1012, 40],
        [7.7, 89, 1.4, 1011, 32],
        [8.2, 91, 0.9, 1014, 37],
        [8.1, 90, 1.2, 1012, 35]
    ])

    detector = SensorAnomalyDetector()
    detector.fit(normal_data)

    test_data = [
        [8.0, 90, 1.0, 1012, 36],
        [150.0, 10, 80.0, 500, 900]
    ]

    results = detector.predict(test_data)

    print("\nMISTMAP SENSOR ANOMALY DETECTION")
    print("-" * 45)

    for reading, result in zip(test_data, results):
        print("\nSensor reading:", reading)
        print("Status:", result["status"])
        print("Anomaly score:", result["anomaly_score"])
        print("Detection method:", result["detection_method"])

    print("\nAnomaly detection test completed!")
