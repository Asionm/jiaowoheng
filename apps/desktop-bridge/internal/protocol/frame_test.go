package protocol

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestFrameKeepsSeqNullDistinctFromZero(t *testing.T) {
	control := Control(TypeHello, "hello:1", map[string]any{"device_name": "pc"}).Bytes()
	if !strings.Contains(string(control), `"seq":null`) {
		t.Fatalf("控制帧应显式带 seq:null，实际 %s", control)
	}

	up := Upframe(TypeTaskProgress, "f:1", "task-1", 0, map[string]any{}).Bytes()
	if strings.Contains(string(up), `"seq":null`) {
		t.Fatalf("序号 0 不能被写成 null，实际 %s", up)
	}
	if !strings.Contains(string(up), `"seq":0`) {
		t.Fatalf("序号 0 应原样出现，实际 %s", up)
	}
}

func TestDecodeIgnoresUnknownFields(t *testing.T) {
	// 云端以后加字段时，旧版桌面必须还能解出信封。
	frame, err := Decode([]byte(`{"v":1,"type":"task.new","id":"t:new:1","task_id":"t","seq":3,` +
		`"payload":{"task_id":"t","agent":"mock","title":"标题","prompt":"正文","brand_new":{"a":1}}}`))
	if err != nil {
		t.Fatal(err)
	}
	spec, err := frame.Spec()
	if err != nil {
		t.Fatal(err)
	}
	if spec.TaskID != "t" || spec.Agent != "mock" || spec.Title != "标题" {
		t.Fatalf("spec 还原不完整: %+v", spec)
	}
}

func TestSpecRejectsFrameWithoutTaskID(t *testing.T) {
	frame, err := Decode([]byte(`{"v":1,"type":"task.new","id":"x","payload":{"agent":"mock"}}`))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := frame.Spec(); err == nil {
		t.Fatal("缺 task_id 的 task.new 必须报错，否则会跑一个无法回报的任务")
	}
}

func TestSpecDefaultsNumbers(t *testing.T) {
	frame, err := Decode([]byte(`{"v":1,"type":"task.new","id":"x","task_id":"t",` +
		`"payload":{"lease_seconds":120,"attempt":2,"model_role":null}}`))
	if err != nil {
		t.Fatal(err)
	}
	spec, err := frame.Spec()
	if err != nil {
		t.Fatal(err)
	}
	if spec.LeaseSeconds != 120 || spec.Attempt != 2 {
		t.Fatalf("数字字段没还原: %+v", spec)
	}
	if spec.ModelRole != "" {
		t.Fatalf("null 的 model_role 应成空串，实际 %q", spec.ModelRole)
	}
}

func TestClampTrimsOversizedTextAndUnknownKind(t *testing.T) {
	event := Clamp(Event{Kind: "mystery", Text: strings.Repeat("字", MaxEventText+500)})
	if event.Kind != KindLog {
		t.Fatalf("未知 kind 应降级为 log，实际 %q", event.Kind)
	}
	if n := len([]rune(event.Text)); n != MaxEventText {
		t.Fatalf("正文应截到 %d 个字符，实际 %d", MaxEventText, n)
	}
}

func TestUpframeRoundTrip(t *testing.T) {
	original := Progress("p:1", "task-1", 42, Event{Kind: KindMessage, Text: "进度"})
	restored, err := Decode(original.Bytes())
	if err != nil {
		t.Fatal(err)
	}
	if restored.Seq == nil || *restored.Seq != 42 {
		t.Fatalf("seq 丢失: %+v", restored.Seq)
	}
	if restored.TaskID != "task-1" || restored.Type != TypeTaskProgress {
		t.Fatalf("信封字段丢失: %+v", restored)
	}
	var payload struct {
		Event Event `json:"event"`
	}
	if data, err := json.Marshal(restored.Payload); err != nil {
		t.Fatal(err)
	} else if err := json.Unmarshal(data, &payload); err != nil {
		t.Fatal(err)
	}
	if payload.Event.Text != "进度" || payload.Event.Kind != KindMessage {
		t.Fatalf("事件正文丢失: %+v", payload.Event)
	}
}

func TestDecodeRejectsFrameWithoutType(t *testing.T) {
	if _, err := Decode([]byte(`{"v":1,"id":"a"}`)); err == nil {
		t.Fatal("无 type 的帧必须报错：它会被云端整批判 unknown_type")
	}
}

func TestBytesFallsBackWhenPayloadUnencodable(t *testing.T) {
	frame := Control(TypeTaskProgress, "c:1", map[string]any{"bad": make(chan int)})
	decoded, err := Decode(frame.Bytes())
	if err != nil {
		t.Fatalf("编码失败应降级成错误帧而不是产出不合法 JSON: %v", err)
	}
	if decoded.Type != TypeTaskError {
		t.Fatalf("应降级为 task.error，实际 %q", decoded.Type)
	}
}
