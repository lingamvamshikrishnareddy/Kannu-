import { AnekLatin_400Regular, AnekLatin_500Medium, AnekLatin_600SemiBold, AnekLatin_700Bold, useFonts } from "@expo-google-fonts/anek-latin";
import Feather from "@expo/vector-icons/Feather";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { createNavigationContainerRef, DarkTheme, DefaultTheme, NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { focusManager, QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import * as Notifications from "expo-notifications";
import * as SplashScreen from "expo-splash-screen";
import { StatusBar } from "expo-status-bar";
import { useEffect, useMemo, useState } from "react";
import { AppState, Platform, useColorScheme } from "react-native";
import { SafeAreaProvider, useSafeAreaInsets } from "react-native-safe-area-context";
import type { Me, Overview } from "../../shared/types";
import { api, ApiError, restore, signOut, whenSignedOut } from "./client";
import { LiveProvider } from "./live";
import { showNow, turnOffPush } from "./push";
import { AlertScreen, AlertsScreen } from "./screens/Alerts";
import { AccountScreen, SignInScreen } from "./screens/Account";
import { AttendanceScreen } from "./screens/Attendance";
import { CameraScreen, CamerasScreen } from "./screens/Cameras";
import { CheckScreen, EntryScreen } from "./screens/Entry";
import { Session, type Stack, useMe } from "./session";
import { font, useColours } from "./theme";
import { Load } from "./ui";

void SplashScreen.preventAutoHideAsync();
const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 15000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500) } },
});
const nav = createNavigationContainerRef<Stack>();
const Stacks = createNativeStackNavigator<Stack>();
const Tabs = createBottomTabNavigator();
type Icon = keyof typeof Feather.glyphMap;

function Home() {
  const c = useColours();
  const insets = useSafeAreaInsets();
  const { can } = useMe();
  const o = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/overview"), refetchInterval: 60000 });
  const icon = (name: Icon) => ({ color, size }: { color: string; size: number }) => <Feather name={name} color={color} size={size} />;
  return (
    <Tabs.Navigator screenOptions={{
      headerStyle: { backgroundColor: c.green }, headerTintColor: c.greenInk, headerTitleStyle: { fontFamily: font.head, fontSize: 21 },
      tabBarActiveTintColor: c.act, tabBarInactiveTintColor: c.soft, tabBarLabelStyle: { fontFamily: font.medium, fontSize: 12, lineHeight: 17 },
      tabBarStyle: { backgroundColor: c.paper, borderTopColor: c.line, height: 60 + insets.bottom, paddingTop: 4 },
    }}>
      <Tabs.Screen name="Alerts" component={AlertsScreen} options={{ tabBarIcon: icon("bell"), tabBarBadge: o.data?.open_alerts || undefined,
        tabBarBadgeStyle: { backgroundColor: c.marigold, color: "#241a00" } }} />
      <Tabs.Screen name="Cameras" component={CamerasScreen} options={{ tabBarIcon: icon("video") }} />
      {can("operator") && <Tabs.Screen name="Attendance" component={AttendanceScreen} options={{ tabBarIcon: icon("calendar") }} />}
      {can("operator") && <Tabs.Screen name="Entry" component={EntryScreen} options={{ title: "Entry checks", tabBarLabel: "Entry", tabBarIcon: icon("shield") }} />}
      <Tabs.Screen name="Account" component={AccountScreen} options={{ tabBarIcon: icon("user") }} />
    </Tabs.Navigator>
  );
}

function openAlert(data: Record<string, unknown> | undefined) {
  if (typeof data?.alert === "string" && nav.isReady()) nav.navigate("Alert", { id: data.alert });
}

function SignedIn({ leave }: { leave: () => void }) {
  const q = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me"), staleTime: 60000 });
  const c = useColours();
  const dark = useColorScheme() === "dark";
  const theme = useMemo(() => {
    const base = dark ? DarkTheme : DefaultTheme;
    return { ...base, colors: { ...base.colors, background: c.ground, card: c.paper, text: c.ink, border: c.line, primary: c.act } };
  }, [dark, c]);
  useEffect(() => {
    if (Platform.OS === "web") return;
    const sub = Notifications.addNotificationResponseReceivedListener((r) => openAlert(r.notification.request.content.data));
    return () => sub.remove();
  }, []);
  return (
    <Load q={q}>
      {(me) => (
        <Session.Provider value={{ me, leave }}>
          <LiveProvider onAlert={(a) => void showNow(a)}>
            <NavigationContainer ref={nav} theme={theme} onReady={() => {
              if (Platform.OS !== "web") openAlert(Notifications.getLastNotificationResponse()?.notification.request.content.data);
            }}>
              <Stacks.Navigator screenOptions={{ headerStyle: { backgroundColor: c.green }, headerTintColor: c.greenInk,
                headerTitleStyle: { fontFamily: font.head, fontSize: 20 }, headerBackButtonDisplayMode: "minimal" }}>
                <Stacks.Screen name="Home" component={Home} options={{ headerShown: false }} />
                <Stacks.Screen name="Alert" component={AlertScreen} options={{ title: "Alert" }} />
                <Stacks.Screen name="Camera" component={CameraScreen} options={({ route }) => ({ title: route.params.name })} />
                <Stacks.Screen name="Check" component={CheckScreen} options={{ title: "Record the check", presentation: "modal" }} />
              </Stacks.Navigator>
            </NavigationContainer>
          </LiveProvider>
        </Session.Provider>
      )}
    </Load>
  );
}

export function App() {
  const [fonts, fontError] = useFonts({ AnekLatin_400Regular, AnekLatin_500Medium, AnekLatin_600SemiBold, AnekLatin_700Bold });
  const [state, setState] = useState<"start" | "out" | "in">("start");
  useEffect(() => {
    whenSignedOut(() => { client.clear(); setState("out"); });
    void restore().then((s) => setState(s ? "in" : "out"));
    const sub = AppState.addEventListener("change", (s) => focusManager.setFocused(s === "active"));
    return () => sub.remove();
  }, []);
  const ready = (fonts || !!fontError) && state !== "start";
  useEffect(() => { if (ready) void SplashScreen.hideAsync(); }, [ready]);
  if (!ready) return null;
  async function leave() {
    await turnOffPush().catch(() => {});
    await signOut();
    client.clear();
    setState("out");
  }
  return (
    <SafeAreaProvider>
      <StatusBar style="light" />
      <QueryClientProvider client={client}>
        {state === "in" ? <SignedIn leave={leave} /> : <SignInScreen onDone={(me) => { client.setQueryData(["me"], me); setState("in"); }} />}
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}
