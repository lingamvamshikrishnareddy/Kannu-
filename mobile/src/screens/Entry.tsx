import { useNavigation, useRoute, type RouteProp } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import * as ImagePicker from "expo-image-picker";
import { useState } from "react";
import { Image, KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { dayIn, type EntryCheck, type EntryPage, when } from "../../../shared/types";
import { api } from "../client";
import { type Stack, useMe } from "../session";
import { useColours } from "../theme";
import { Button, Choice, Empty, Field, Load, Panel, Text } from "../ui";

const ADVICE: Record<string, string> = {
  drugs: "Don't open, taste or test it. Put it aside, keep other people away and call the police.",
  weapon: "Keep your distance, don't try to take it by force, and call the police.",
};

function useToday() {
  const { tz } = useMe();
  const day = dayIn(tz);
  return useQuery({ queryKey: ["entry", day], queryFn: () => api<EntryPage>(`/entry-checks?start=${day}&end=${day}`) });
}

export function EntryScreen() {
  const c = useColours();
  const { tz } = useMe();
  const go = useNavigation<NativeStackNavigationProp<Stack>>();
  const queries = useQueryClient();
  const q = useToday();
  const [gate, setGate] = useState("");
  const [every, setEvery] = useState("10");
  const [last, setLast] = useState<"idle" | "pass" | "pick">("idle");
  const [count, setCount] = useState(0);
  const reload = () => queries.invalidateQueries({ queryKey: ["entry"] });
  async function draw() {
    const one_in = Math.min(1000, Math.max(1, parseInt(every, 10) || 10));
    const r = await api<{ picked: boolean; check: EntryCheck | null }>("/entry-checks/draw", "POST", { gate, one_in });
    setLast(r.picked ? "pick" : "pass");
    setCount((n) => n + 1);
    void reload();
    if (r.check) go.navigate("Check", { id: r.check.id });
  }
  async function start(reason: "alarm" | "request") {
    const e = await api<EntryCheck>("/entry-checks", "POST", { gate, reason });
    void reload();
    go.navigate("Check", { id: e.id });
  }
  const pick = last === "pick";
  return (
    <ScrollView contentContainerStyle={{ padding: 14, gap: 14 }} keyboardShouldPersistTaps="handled">
      <View accessibilityLiveRegion="assertive" style={{ backgroundColor: pick ? c.marigold : c.sunk, borderRadius: 6, padding: 24, alignItems: "center" }}>
        <Text kind="head" style={[{ textAlign: "center" }, pick && { color: "#241a00" }]}>{pick ? "Please check this person" : last === "pass" ? "May go in" : "Ready"}</Text>
        <Text style={[{ textAlign: "center" }, pick && { color: "#241a00" }]}>
          {last === "idle" ? "Press Next person each time someone arrives." : `Person ${count}. ${pick ? "Picked by the random draw." : "Not picked."}`}</Text>
      </View>
      <Button big tone="main" title="Next person" onPress={draw} />
      <View style={{ flexDirection: "row", gap: 10 }}><Button title="Detector went off" onPress={() => start("alarm")} /><Button title="Other reason" onPress={() => start("request")} /></View>
      <View style={{ flexDirection: "row", gap: 10 }}>
        <View style={{ flex: 1 }}><Field label="Gate" value={gate} placeholder="Main gate" maxLength={80} onChangeText={setGate} /></View>
        <View style={{ flex: 1 }}><Field label="Check one in" value={every} keyboardType="number-pad" maxLength={4} onChangeText={setEvery} hint="people on average" /></View></View>
      <Text kind="bold">Checks today</Text>
      <Load q={q}>
        {(d) => d.items.length ? <>{d.items.map((e) => (
          <Panel key={e.id}><Text kind="bold">{e.result === "open" ? "Not finished" : d.results[e.result] ?? e.result}</Text>
            <Text kind="small" soft>{when(e.created_at, tz)}{e.gate ? `, ${e.gate}` : ""}, {e.guard}{e.note ? `. ${e.note}` : ""}</Text>
            {e.result === "open" && <Button title="Finish" onPress={() => go.navigate("Check", { id: e.id })} />}</Panel>
        ))}</> : <Empty title="No checks yet" />}
      </Load>
    </ScrollView>
  );
}

export function CheckScreen() {
  const { id } = useRoute<RouteProp<Stack, "Check">>().params;
  const go = useNavigation();
  const queries = useQueryClient();
  const q = useToday();
  const [result, setResult] = useState("cleared");
  const [note, setNote] = useState("");
  const [subject, setSubject] = useState("");
  const [photo, setPhoto] = useState<ImagePicker.ImagePickerAsset | null>(null);
  const found = result !== "cleared";
  async function shoot() {
    if (Platform.OS !== "web" && !(await ImagePicker.requestCameraPermissionsAsync()).granted)
      throw new Error("Allow the camera for Pehrio in the phone's settings");
    const r = await ImagePicker.launchCameraAsync({ mediaTypes: ["images"], quality: 0.7 });
    if (!r.canceled) setPhoto(r.assets[0]);
  }
  async function save() {
    if (photo && found) {
      const form = new FormData();
      // React Native sends a file by its address on the phone; the browser types don't know that form.
      form.append("photo", { uri: photo.uri, name: "item.jpg", type: photo.mimeType ?? "image/jpeg" } as unknown as Blob);
      await api(`/entry-checks/${id}/photo`, "POST", form);
    }
    await api(`/entry-checks/${id}/decide`, "POST", { result, note, subject });
    void queries.invalidateQueries({ queryKey: ["entry"] });
    go.goBack();
  }
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={{ padding: 16, gap: 16, paddingBottom: 40 }} keyboardShouldPersistTaps="handled">
        <Text>Ask politely and check the way your rules allow. Then record what you found.</Text>
        <Load q={q}>{(d) => <Choice value={result} onChange={setResult} options={Object.entries(d.results)} />}</Load>
        {ADVICE[result] && <Panel tone="note"><Text>{ADVICE[result]}</Text></Panel>}
        {found && <>
          <Field label="What was found" multiline value={note} maxLength={2000} onChangeText={setNote} />
          <Field label="Person's name" hint="Leave empty if you don't need it" value={subject} maxLength={120} onChangeText={setSubject} />
          {photo && <Image source={{ uri: photo.uri }} style={{ width: "100%", height: 200, borderRadius: 6 }} resizeMode="cover" accessibilityLabel="Photo of the item" />}
          <Button title={photo ? "Take another photo" : "Photo of the item"} onPress={shoot} />
        </>}
        <Text kind="small" soft>{found ? "The result can't be changed after saving." : "Nothing about a cleared person is kept."}</Text>
        <Button tone="main" title="Save result" onPress={save} />
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
