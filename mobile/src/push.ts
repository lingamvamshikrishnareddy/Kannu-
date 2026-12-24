import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";
import type { Alert, Severity } from "../../shared/types";
import { api } from "./client";

if (Platform.OS !== "web")
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
  });

async function allowed(): Promise<boolean> {
  if (Platform.OS === "android")
    await Notifications.setNotificationChannelAsync("alerts", {
      name: "Camera alerts", importance: Notifications.AndroidImportance.MAX, vibrationPattern: [0, 300, 200, 300], sound: "default",
    });
  const now = await Notifications.getPermissionsAsync();
  return now.granted || (await Notifications.requestPermissionsAsync()).granted;
}

const KEY = "pehrio.push";
let token = Platform.OS === "web" ? "" : (SecureStore.getItem(KEY) ?? ""); // remembered, so that signing out can end it
export const pushIsOn = () => token !== "";

/** Asks the phone for permission and tells the server where to send alerts. Throws a readable reason if it can't. */
export async function turnOnPush(min_severity: Severity) {
  if (Platform.OS === "web" || !Device.isDevice) throw new Error("Push messages work only on a real phone");
  if (!(await allowed())) throw new Error("Allow notifications for Pehrio in the phone's settings, then try again");
  const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
  if (!projectId) throw new Error("This build has no push project yet. See docs/MOBILE.md, section Push messages.");
  const got = (await Notifications.getExpoPushTokenAsync({ projectId })).data;
  await api("/phone", "PUT", { token: got, min_severity });
  await SecureStore.setItemAsync(KEY, got);
  token = got;
}
export async function turnOffPush() {
  if (!token) return;
  await api(`/phone?token=${encodeURIComponent(token)}`, "DELETE");
  await SecureStore.deleteItemAsync(KEY);
  token = "";
}

/** While the app is open the live connection is faster than push, so the phone shows the message itself. */
export async function showNow(a: Alert) {
  if (Platform.OS === "web" || token || a.severity === "low") return; // with a push token the message comes anyway
  if (!(await Notifications.getPermissionsAsync()).granted) return;
  await Notifications.scheduleNotificationAsync({
    content: { title: a.title, body: a.source, data: { alert: a.id }, sound: "default" },
    trigger: Platform.OS === "android" ? { type: Notifications.SchedulableTriggerInputTypes.TIME_INTERVAL, seconds: 1, channelId: "alerts" } : null,
  });
}
