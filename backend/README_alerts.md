# MistMap alert module

- `alert_engine.py` validates severity and creates an auditable alert envelope.
- `notify.py` publishes through SNS only when `SNS_TOPIC_ARN` is configured.
- `translate.py` contains reviewed fixed HIGH/SEVERE templates for English, Hindi and Tamil.
- `voice.py` is an explicit provider contract; it does not generate or deliver calls yet.

Do not present demo alerts as operational warnings. Configure IAM, provider credentials, consent, retry policy and delivery logging before enabling notifications.
