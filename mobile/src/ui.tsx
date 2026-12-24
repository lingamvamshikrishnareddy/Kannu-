import { useState, type ReactNode } from "react";
import {
  ActivityIndicator, Alert as Dialog, Platform, Pressable, StyleSheet, Text as RNText, TextInput, View, type TextInputProps, type TextProps,
} from "react-native";
import { SEVERITY, type Severity } from "../../shared/types";
import { message } from "./client";
import { font, severityColours, useColours } from "./theme";

export function Text({ kind = "body", soft, style, ...rest }: TextProps & { kind?: "body" | "bold" | "head" | "small"; soft?: boolean }) {
  const c = useColours();
  const size = { body: 16, bold: 16, head: 26, small: 14 }[kind];
  return (
    <RNText {...rest} maxFontSizeMultiplier={1.6} style={[{
      color: soft ? c.soft : c.ink, fontSize: size, lineHeight: Math.round(size * 1.4),
      fontFamily: kind === "head" ? font.head : kind === "bold" ? font.bold : font.body,
    }, style]} />
  );
}

export function Button({ title, onPress, tone = "plain", disabled, big }: {
  title: string; onPress: () => unknown; tone?: "main" | "plain" | "danger"; disabled?: boolean; big?: boolean;
}) {
  const c = useColours();
  const [busy, setBusy] = useState(false);
  const off = disabled || busy;
  const press = async () => {
    setBusy(true);
    try { await onPress(); } catch (e) { warn(message(e)); } finally { setBusy(false); }
  };
  return (
    <Pressable onPress={press} disabled={off} accessibilityRole="button" accessibilityState={{ disabled: off, busy }}
      style={({ pressed }) => [s.btn, big && { minHeight: 64 }, {
        backgroundColor: tone === "main" ? c.act : c.paper, borderColor: tone === "main" ? c.act : c.line, opacity: off ? 0.55 : pressed ? 0.8 : 1,
      }]}>
      {busy ? <ActivityIndicator color={tone === "main" ? c.actInk : c.act} />
        : <Text kind="bold" style={{ color: tone === "main" ? c.actInk : tone === "danger" ? c.red : c.ink, fontSize: big ? 20 : 16, textAlign: "center" }}>{title}</Text>}
    </Pressable>
  );
}

export function Field({ label, hint, ...rest }: TextInputProps & { label: string; hint?: string }) {
  const c = useColours();
  return (
    <View style={{ gap: 4 }}>
      <Text kind="bold">{label}</Text>
      <TextInput accessibilityLabel={label} placeholderTextColor={c.soft} {...rest} style={[s.input, {
        borderColor: c.soft, backgroundColor: c.paper, color: c.ink, fontFamily: font.body }, rest.multiline && { minHeight: 90, textAlignVertical: "top" }, rest.style]} />
      {hint && <Text kind="small" soft>{hint}</Text>}
    </View>
  );
}

export function Severe({ level }: { level: Severity }) {
  const [bg, ink] = severityColours(useColours(), level);
  return <View style={{ backgroundColor: bg, borderRadius: 4, paddingHorizontal: 8, alignSelf: "flex-start" }}>
    <Text kind="small" style={{ color: ink, fontFamily: font.bold }}>{SEVERITY[level]}</Text></View>;
}

export function Choice<T extends string>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  const c = useColours();
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
      {options.map(([v, text]) => (
        <Pressable key={v} onPress={() => onChange(v)} accessibilityRole="button" accessibilityState={{ selected: v === value }}
          style={{ paddingHorizontal: 14, minHeight: 44, justifyContent: "center", borderRadius: 6, borderWidth: 1,
            borderColor: v === value ? c.act : c.line, backgroundColor: v === value ? c.act : c.paper }}>
          <Text kind="bold" style={{ color: v === value ? c.actInk : c.ink, fontSize: 15 }}>{text}</Text>
        </Pressable>
      ))}
    </View>
  );
}

export function Panel({ children, tone }: { children: ReactNode; tone?: "note" }) {
  const c = useColours();
  return <View style={{ backgroundColor: tone ? c.marigoldWash : c.paper, borderColor: c.line, borderWidth: tone ? 0 : 1, borderRadius: 6, padding: 14, gap: 8 }}>{children}</View>;
}

export function Empty({ title, text }: { title: string; text?: string }) {
  return <View style={{ alignItems: "center", padding: 36, gap: 8 }}>
    <Text kind="bold" style={{ textAlign: "center" }}>{title}</Text>{text && <Text soft style={{ textAlign: "center" }}>{text}</Text>}</View>;
}

/** Whatever a query is doing: loading, failed with a way to retry, or done. */
export function Load<T>({ q, children }: { q: { data?: T; error: unknown; refetch: () => unknown }; children: (d: T) => ReactNode }) {
  const c = useColours();
  if (q.data !== undefined) return <>{children(q.data)}</>;
  if (q.error) return <View style={{ padding: 24, gap: 14 }}><Text style={{ textAlign: "center" }}>{message(q.error)}</Text>
    <Button title="Try again" onPress={() => q.refetch()} /></View>;
  return <ActivityIndicator style={{ padding: 40 }} size="large" color={c.act} />;
}

export function warn(text: string) {
  if (Platform.OS === "web") globalThis.alert(text);
  else Dialog.alert(text);
}

const s = StyleSheet.create({
  btn: { minHeight: 48, borderRadius: 6, borderWidth: 1, paddingHorizontal: 16, paddingVertical: 8, justifyContent: "center", flexGrow: 1 },
  input: { borderWidth: 1, borderRadius: 6, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16, minHeight: 48 },
});
