import { useNavigation, useRoute, type RouteProp } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ActivityIndicator, FlatList, Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { type Alert, type AlertPage, type AlertStatus, when } from "../../../shared/types";
import { api, picture } from "../client";
import { useLive } from "../live";
import { type Stack, useMe } from "../session";
import { useColours } from "../theme";
import { Button, Choice, Empty, Field, Load, Panel, Severe, Text } from "../ui";

export function AlertsScreen() {
  const c = useColours();
  const { tz } = useMe();
  const { connected } = useLive();
  const go = useNavigation<NativeStackNavigationProp<Stack>>();
  const [status, setStatus] = useState<AlertStatus | "all">("new");
  const q = useInfiniteQuery({
    queryKey: ["alerts", status], initialPageParam: 1,
    queryFn: ({ pageParam }) => api<AlertPage>(`/alerts?status=${status}&page=${pageParam}`),
    getNextPageParam: (p) => (p.page < p.pages ? p.page + 1 : undefined),
  });
  // A new alert shifts the pages, so the same one can come twice.
  const items = [...new Map(q.data?.pages.flatMap((p) => p.items).map((a) => [a.id, a])).values()];
  return (
    <View style={{ flex: 1 }}>
      <View style={{ padding: 12, gap: 8 }}>
        <Choice value={status} onChange={setStatus} options={[["new", "New"], ["confirmed", "Confirmed"], ["dismissed", "False"], ["all", "All"]]} />
        {!connected && <Text kind="small" soft>Connecting. New alerts may come late.</Text>}
      </View>
      <Load q={q}>
        {() => (
          <FlatList data={items} keyExtractor={(a) => a.id} refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => void q.refetch()}
            onEndReached={() => { if (q.hasNextPage && !q.isFetchingNextPage) void q.fetchNextPage(); }} contentContainerStyle={{ paddingBottom: 24 }}
            ListEmptyComponent={<Empty title={status === "new" ? "No new alerts" : "Nothing here"} text={status === "new" ? "New alerts appear here within seconds." : undefined} />}
            ListFooterComponent={q.isFetchingNextPage ? <ActivityIndicator color={c.act} style={{ padding: 16 }} /> : undefined}
            renderItem={({ item: a }) => (
              <Pressable onPress={() => go.navigate("Alert", { id: a.id })} accessibilityRole="button"
                style={({ pressed }) => ({ flexDirection: "row", gap: 12, padding: 12, borderBottomWidth: 1, borderColor: c.line, backgroundColor: pressed ? c.sunk : c.paper })}>
                <View style={{ width: 104, height: 66, borderRadius: 4, overflow: "hidden", backgroundColor: c.sunk }}>
                  {a.has_snapshot && <Image source={picture(`/alerts/${a.id}/snapshot`)} style={{ width: "100%", height: "100%" }} />}
                </View>
                <View style={{ flex: 1, gap: 2 }}>
                  <Text kind="bold">{a.title}</Text>
                  <Text kind="small" soft>{a.source}, {when(a.occurred_at, tz)}</Text>
                  <Severe level={a.severity} />
                </View>
              </Pressable>
            )} />
        )}
      </Load>
    </View>
  );
}

export function AlertScreen() {
  const { id } = useRoute<RouteProp<Stack, "Alert">>().params;
  const go = useNavigation<NativeStackNavigationProp<Stack>>();
  const { tz, can } = useMe();
  const queries = useQueryClient();
  const q = useQuery({ queryKey: ["alert", id], queryFn: () => api<Alert>(`/alerts/${id}`) });
  const [note, setNote] = useState<string | null>(null);
  async function change(body: { status?: AlertStatus; note?: string }) {
    queries.setQueryData(["alert", id], await api<Alert>(`/alerts/${id}`, "PATCH", body));
    for (const key of ["alerts", "overview"]) void queries.invalidateQueries({ queryKey: [key] });
  }
  async function mark(status: AlertStatus) {
    await change({ status, ...(note !== null && { note }) });
    if (status !== "new" && go.canGoBack()) go.goBack();
  }
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined} keyboardVerticalOffset={90}>
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingBottom: 40 }}>
        <Load q={q}>
          {(a) => (
            <>
              {a.has_snapshot && <Image source={picture(`/alerts/${a.id}/snapshot`)} resizeMode="contain" accessibilityLabel={`Picture from ${a.source}`}
                style={{ width: "100%", aspectRatio: 16 / 9, backgroundColor: "#0b1512" }} />}
              <View style={{ padding: 16, gap: 14 }}>
                <View style={{ gap: 4 }}><Text kind="head">{a.title}</Text><Severe level={a.severity} />
                  <Text soft>{a.source}, {when(a.occurred_at, tz)}</Text></View>
                {!!a.detail && <Text>{a.detail}</Text>}
                {a.camera_id && <Button title="Look at the camera now" onPress={() => go.navigate("Camera", { id: a.camera_id!, name: a.source })} />}
                {a.handled_at && <Panel><Text>{a.status === "confirmed" ? "Confirmed" : "Marked as false alarm"} by {a.handled_by}, {when(a.handled_at, tz)}</Text></Panel>}
                {can("operator") ? <>
                  <Field label="Note" multiline maxLength={2000} value={note ?? a.note} onChangeText={setNote} />
                  {note !== null && note !== a.note && <Button title="Save note" onPress={() => change({ note }).then(() => setNote(null))} />}
                  <View style={{ flexDirection: "row", gap: 10 }}>
                    {a.status !== "dismissed" && <Button title="False alarm" onPress={() => mark("dismissed")} />}
                    {a.status !== "confirmed" && <Button tone="main" title="Confirm it is real" onPress={() => mark("confirmed")} />}
                  </View>
                  {a.status !== "new" && <Button title="Move back to new" onPress={() => mark("new")} />}
                </> : !!a.note && <Text>{a.note}</Text>}
              </View>
            </>
          )}
        </Load>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
