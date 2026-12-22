// Type-safe translation keys: t("status.ok") is checked against messages/en.json.
type Messages = typeof import("../messages/en.json");

declare interface IntlMessages extends Messages {}
