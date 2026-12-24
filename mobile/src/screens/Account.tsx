import { useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import type { Me, Severity } from "../../../shared/types";
import { current, message, signIn } from "../client";
import { pushIsOn, turnOffPush, turnOnPush } from "../push";
import { useMe } from "../session";
import { useColours } from "../theme";
import { Button, Choice, Field, Panel, Text } from "../ui";

export function SignInScreen({ onDone }: { onDone: (me: Me) => void }) {
  const c = useColours();
  const [f, set] = useState({ server: "", email: "", password: "" });
  const [error, setError] = useState("");
  async function enter() {
    setError("");
    try {
      onDone(await signIn(f.server, f.email.trim(), f.password));
    } catch (e) {
      setError(message(e));
    }
  }
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: c.green }}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={{ flexGrow: 1, justifyContent: "flex-end" }} keyboardShouldPersistTaps="handled">
          <View style={{ padding: 26, gap: 8 }}>
            <Text kind="head" style={{ color: c.greenInk, fontSize: 38, lineHeight: 44 }}>Pehrio</Text>
            <Text style={{ color: c.greenInk }}>Your cameras already see it. Now you will too.</Text>
          </View>
          <View style={{ backgroundColor: c.ground, padding: 24, gap: 16, borderTopLeftRadius: 14, borderTopRightRadius: 14 }}>
            <Field label="Address" hint="The one you open Pehrio with in the browser" placeholder="cameras.example.com" autoCapitalize="none" autoCorrect={false}
              keyboardType="url" value={f.server} onChangeText={(server) => set({ ...f, server })} />
            <Field label="Email" autoCapitalize="none" autoCorrect={false} keyboardType="email-address" autoComplete="email" value={f.email} onChangeText={(email) => set({ ...f, email })} />
            <Field label="Password" secureTextEntry autoComplete="current-password" value={f.password} onChangeText={(password) => set({ ...f, password })} onSubmitEditing={enter} />
            {!!error && <Text accessibilityRole="alert" style={{ color: c.red }}>{error}</Text>}
            <Button tone="main" title="Sign in" disabled={!f.server || !f.email || !f.password} onPress={enter} />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

export function AccountScreen() {
  const { user, organization, leave } = useMe();
  const [from, setFrom] = useState<Severity>("medium");
  const [state, setState] = useState(pushIsOn() ? "On." : "");
  return (
    <ScrollView contentContainerStyle={{ padding: 16, gap: 18 }}>
      <Panel><Text kind="bold">{user.name}</Text><Text soft>{user.email}</Text><Text soft>{organization.name}</Text><Text kind="small" soft>{current()?.server}</Text></Panel>
      <View style={{ gap: 10 }}>
        <Text kind="bold">Alerts on this phone</Text>
        <Choice value={from} onChange={setFrom} options={[["high", "Only urgent"], ["medium", "Medium and up"], ["low", "All"]]} />
        <Button tone="main" title="Send alerts to this phone" onPress={async () => { await turnOnPush(from); setState("On. Alerts reach this phone even when the app is closed."); }} />
        <Button title="Stop alerts on this phone" onPress={async () => { await turnOffPush(); setState("Off."); }} />
        {!!state && <Text accessibilityLiveRegion="polite">{state}</Text>}
        <Text kind="small" soft>The message shows only the kind of alert and the camera's name. Pictures stay in the app.</Text>
      </View>
      <Button tone="danger" title="Sign out" onPress={leave} />
    </ScrollView>
  );
}
