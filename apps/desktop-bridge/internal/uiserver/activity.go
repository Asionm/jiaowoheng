package uiserver

import (
	"fmt"
	"strings"

	"jiawoheng/desktop-bridge/internal/protocol"
)

// describeFrame 把一帧已落盘的上行事件写成界面活动条上的一行。
//
// 这里只翻译"发生了什么"，不重新判断任何事：帧能进队列就说明闸门已经过了。
func describeFrame(frame *protocol.Frame) activityView {
	activity := activityView{
		TS:     fallback(frame.TS, protocol.Stamp()),
		Type:   frame.Type,
		TaskID: frame.TaskID,
		Text:   frameText(frame),
	}
	if frame.Seq != nil {
		activity.Seq = *frame.Seq
	}
	return activity
}

func frameText(frame *protocol.Frame) string {
	switch frame.Type {
	case protocol.TypeTaskAccepted:
		return "本机已接单"
	case protocol.TypeTaskRejected:
		return "本机拒绝：" + fallback(textOf(frame.Payload["reason"]), textOf(frame.Payload["reason_code"]))
	case protocol.TypeTaskState:
		state := textOf(frame.Payload["state"])
		detail := textOf(frame.Payload["detail"])
		if detail == "" {
			return "状态：" + fallback(state, "（未给）")
		}
		return "状态：" + fallback(state, "（未给）") + " · " + detail
	case protocol.TypeTaskProgress:
		return progressText(frame.Payload)
	case protocol.TypeTaskUsage:
		return fmt.Sprintf("用量：输入 %d / 输出 %d tokens",
			intOf(frame.Payload["input_tokens"]), intOf(frame.Payload["output_tokens"]))
	case protocol.TypeTaskArtifact:
		return "产物：" + fallback(textOf(frame.Payload["name"]), textOf(frame.Payload["kind"]))
	case protocol.TypeTaskDone:
		return "执行结束：" + fallback(textOf(frame.Payload["summary"]), "未给摘要")
	case protocol.TypeTaskError:
		return "执行失败：" + fallback(textOf(frame.Payload["message"]), textOf(frame.Payload["code"]))
	case protocol.TypeAgentsSync:
		return "能力清单已同步到云端"
	default:
		return frame.Type
	}
}

func progressText(payload map[string]any) string {
	event, ok := payload["event"].(protocol.Event)
	if !ok {
		return "进度"
	}
	switch event.Kind {
	case protocol.KindToolCall:
		return "调用 " + fallback(event.Text, event.Name)
	case protocol.KindToolOutput:
		return "结果 " + fallback(event.Text, event.Name)
	case protocol.KindFileChange:
		return "改动 " + fallback(event.Path, event.Name)
	case protocol.KindError:
		return "出错 " + fallback(event.Text, "未给原因")
	case protocol.KindQuestion:
		return "反问 " + fallback(event.Text, "未给内容")
	case protocol.KindUsage:
		return "用量统计"
	case protocol.KindArtifact:
		return "产物 " + fallback(event.Name, event.Path)
	default:
		return fallback(event.Text, "进度")
	}
}

func textOf(value any) string {
	text, _ := value.(string)
	return strings.TrimSpace(text)
}

func intOf(value any) int {
	switch typed := value.(type) {
	case int:
		return typed
	case int64:
		return int(typed)
	case float64:
		return int(typed)
	default:
		return 0
	}
}

func fallback(value, empty string) string {
	if strings.TrimSpace(value) == "" {
		return empty
	}
	return value
}
