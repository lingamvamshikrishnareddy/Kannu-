import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { FlatList, View } from "react-native";
import { addDays, type AttendanceRow, clock, dayIn, dayLabel, duration } from "../../../shared/types";
import { api } from "../client";
import { useMe } from "../session";
import { useColours } from "../theme";
import { Button, Empty, Load, Text } from "../ui";

export function AttendanceScreen() {
  const c = useColours();
  const { tz } = useMe();
  const today = dayIn(tz);
  const [day, setDay] = useState(today);
  const q = useQuery({ queryKey: ["attendance", day], queryFn: () => api<{ rows: AttendanceRow[] }>(`/attendance?start=${day}&end=${day}`) });
  const rows = q.data?.rows ?? [];
  const here = rows.filter((r) => r.status !== "absent").length;
  return (
    <View style={{ flex: 1 }}>
      <View style={{ padding: 12, gap: 10 }}>
        <View style={{ flexDirection: "row", gap: 10 }}>
          <Button title="Day before" onPress={() => setDay(addDays(day, -1))} />
          <Button title={day === today ? "Today" : "Day after"} disabled={day === today} onPress={() => setDay(addDays(day, 1))} />
        </View>
        <View><Text kind="head">{dayLabel(day, true)}</Text>
          {rows.length > 0 && <Text soft>{here} of {rows.length} came, {rows.filter((r) => r.status === "late").length} late</Text>}</View>
      </View>
      <Load q={q}>
        {() => (
          <FlatList data={rows} keyExtractor={(r) => r.person_id} refreshing={q.isRefetching} onRefresh={() => void q.refetch()}
            ListEmptyComponent={<Empty title="No people yet" text="An admin adds staff on the website, under Attendance." />}
            renderItem={({ item: r }) => (
              <View style={{ flexDirection: "row", gap: 10, padding: 14, borderBottomWidth: 1, borderColor: c.line, backgroundColor: c.paper }}>
                <View style={{ flex: 1 }}><Text kind="bold">{r.name}</Text><Text kind="small" soft>{[r.code, r.department].filter(Boolean).join(", ")}</Text></View>
                <View style={{ alignItems: "flex-end" }}>
                  <Text kind="bold" style={{ color: r.status === "absent" ? c.red : c.ink }}>
                    {r.status === "absent" ? "Absent" : r.status === "late" ? `Late, ${r.late_minutes} min` : "On time"}</Text>
                  {r.first_in && <Text kind="small" soft>{clock(r.first_in, tz)}{r.last_out ? ` to ${clock(r.last_out, tz)}, ${duration(r.minutes)}` : ""}</Text>}
                </View>
              </View>
            )} />
        )}
      </Load>
    </View>
  );
}
