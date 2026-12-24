import { useNavigation, useRoute, type RouteProp } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { useQuery } from "@tanstack/react-query";
import { FlatList, Image, Pressable, ScrollView, useWindowDimensions, View } from "react-native";
import { type AlertPage, type Camera, when } from "../../../shared/types";
import { api, picture } from "../client";
import { LiveView } from "../live";
import { type Stack, useMe } from "../session";
import { useColours } from "../theme";
import { Empty, Load, Panel, Severe, Text } from "../ui";

const still = (c: Camera) => (c.has_snapshot ? `/cameras/${c.id}/snapshot?v=${c.snapshot_key}` : undefined);

function State({ cam }: { cam: Camera }) {
  const c = useColours();
  const { tz } = useMe();
  const text = !cam.enabled ? "Turned off" : cam.status === "online" ? cam.status_detail || "Online"
    : cam.status === "waiting" ? cam.status_detail || "Waiting for the connector"
    : `${cam.status_detail || "Offline"}${cam.last_frame_at ? ` Last picture: ${when(cam.last_frame_at, tz)}.` : ""}`;
  const colour = cam.enabled && cam.status === "online" ? c.ok : cam.enabled && cam.status === "offline" ? c.red : c.soft;
  return (
    <View style={{ gap: 2 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 7 }}>
        <View style={{ width: 9, height: 9, borderRadius: 5, backgroundColor: colour }} /><Text kind="small" soft style={{ flex: 1 }}>{text}</Text></View>
      {Object.entries(cam.levels ?? {}).map(([k, s]) => <Text key={k} kind="small">{Math.max(0, s.capacity - s.count)} of {s.capacity} parking spaces free</Text>)}
    </View>
  );
}

export function CamerasScreen() {
  const c = useColours();
  const go = useNavigation<NativeStackNavigationProp<Stack>>();
  const columns = useWindowDimensions().width > 700 ? 3 : 2;
  const q = useQuery({ queryKey: ["cameras"], queryFn: () => api<Camera[]>("/cameras") });
  return (
    <Load q={q}>
      {(list) => (
        <FlatList key={columns} numColumns={columns} data={list} keyExtractor={(x) => x.id} refreshing={q.isRefetching} onRefresh={() => void q.refetch()}
          columnWrapperStyle={{ gap: 10 }} contentContainerStyle={{ padding: 10, gap: 10 }}
          ListEmptyComponent={<Empty title="No cameras yet" text="An admin adds them on the website, under Setup." />}
          renderItem={({ item }) => (
            <Pressable accessibilityRole="button" onPress={() => go.navigate("Camera", { id: item.id, name: item.name })}
              style={{ flex: 1 / columns, backgroundColor: c.paper, borderColor: c.line, borderWidth: 1, borderRadius: 6, overflow: "hidden" }}>
              <View style={{ aspectRatio: 16 / 9, backgroundColor: "#0b1512" }}>
                {still(item) && <Image source={picture(still(item)!)} style={{ width: "100%", height: "100%" }} />}</View>
              <View style={{ padding: 10, gap: 2 }}><Text kind="bold">{item.name}</Text><State cam={item} /></View>
            </Pressable>
          )} />
      )}
    </Load>
  );
}

export function CameraScreen() {
  const { id } = useRoute<RouteProp<Stack, "Camera">>().params;
  const go = useNavigation<NativeStackNavigationProp<Stack>>();
  const { tz } = useMe();
  const q = useQuery({ queryKey: ["cameras", id], queryFn: () => api<Camera>(`/cameras/${id}`) });
  const alerts = useQuery({ queryKey: ["alerts", "camera", id], queryFn: () => api<AlertPage>(`/alerts?status=all&camera_id=${id}`) });
  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 30 }}>
      <Load q={q}>
        {(cam) => (
          <>
            {cam.enabled && <LiveView camera={cam.id} still={still(cam)} name={cam.name} />}
            <View style={{ padding: 16, gap: 16 }}>
              <State cam={cam} />
              <View style={{ gap: 6 }}><Text kind="bold">It watches for</Text>
                <Text>{cam.rules.filter((r) => r.enabled).map((r) => r.name).join(", ") || "Nothing yet"}</Text></View>
              <View style={{ gap: 8 }}><Text kind="bold">Latest alerts here</Text>
                {alerts.data?.items.slice(0, 10).map((a) => (
                  <Pressable key={a.id} accessibilityRole="button" onPress={() => go.push("Alert", { id: a.id })}>
                    <Panel><Text kind="bold">{a.title}</Text><View style={{ flexDirection: "row", gap: 10 }}><Severe level={a.severity} />
                      <Text kind="small" soft>{when(a.occurred_at, tz)}</Text></View></Panel></Pressable>
                ))}
                {alerts.data?.items.length === 0 && <Text soft>None so far.</Text>}</View>
            </View>
          </>
        )}
      </Load>
    </ScrollView>
  );
}
