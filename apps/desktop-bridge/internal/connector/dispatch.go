// 下行帧分发：一条帧只做一件事，未知类型记日志后丢掉，绝不因此断连。
//
// 云端下行帧的 ID 由库内状态推导，重连补发的是同一个 ID，所以本地按 ID 去重即可，
// 不需要服务端维护下行游标。result 帧是唯一例外：它是对刚发出的那批帧的应答，
// 每次都必须消费（用它携带的水位截断 outbox）。
package connector

import (
	"encoding/json"
	"fmt"
	"strings"

	"jiawoheng/desktop-bridge/internal/protocol"
)

// handleFrame 处理单帧下行。respond 把必须立刻回到云端的设备级应答发出去，
// HTTP 绑定下可以是只处理 agents.sync 的实现或空实现。
func (c *Connector) handleFrame(frame *protocol.Frame, respond func(*protocol.Frame) error) error {
	if frame == nil {
		return nil
	}
	if respond == nil {
		respond = func(*protocol.Frame) error { return nil }
	}

	switch frame.Type {
	case protocol.TypeHelloOK:
		c.observeHelloOK(frame)
		return nil

	case protocol.TypeResult:
		c.consumeResult(frame)
		return nil

	case protocol.TypePing:
		// 云端 ping 只用于探活；回一个 pong 让服务端把这条连接算作活跃。
		return respond(protocol.Control(protocol.TypePong, "pong:"+frame.ID, nil))
	case protocol.TypePong:
		return nil

	case protocol.TypeTaskNew:
		return c.once(frame, func() error { return c.handleTaskNew(frame) })

	case protocol.TypeTaskCancel:
		return c.once(frame, func() error {
			c.runner.Cancel(frame.TaskID, strings.TrimSpace(textOf(frame.Payload["reason"])))
			return nil
		})

	case protocol.TypeTaskInput:
		return c.once(frame, func() error { return c.handleTaskInput(frame) })

	case protocol.TypeTaskApprove, protocol.TypeTaskDeny:
		return c.once(frame, func() error {
			approved := frame.Type == protocol.TypeTaskApprove
			who := "桌面"
			if approved {
				who = "云端已批准"
			} else {
				who = "云端已拒绝"
			}
			reason := firstNonEmpty(textOf(frame.Payload["reason"]), who)
			if err := c.runner.Approve(frame.TaskID, approved, reason); err != nil {
				c.log.Warn("写入审批结果失败", "task_id", frame.TaskID, "error", err)
				return err
			}
			c.log.Info("收到远端审批", "task_id", frame.TaskID, "approved", approved)
			return nil
		})

	case protocol.TypeAgentsResync:
		return c.once(frame, func() error { return c.handleAgentsResync(respond) })

	case protocol.TypeDeviceRevoked:
		return c.unbind(textOf(frame.Payload["reason"]))

	default:
		c.log.Info("忽略无法识别的下行帧", "type", frame.Type, "task_id", frame.TaskID)
		return nil
	}
}

// handleFrames 处理一批下行帧（HTTP 绑定的 hello / poll / heartbeat 返回值）。
//
// 单帧失败不中断整批：一个坏帧不该让补发的其它任务丢掉。只有解绑才向上报错。
func (c *Connector) handleFrames(frames []*protocol.Frame, respond func(*protocol.Frame) error) error {
	for _, frame := range frames {
		err := c.handleFrame(frame, respond)
		if fatal(err) {
			return err
		}
		if err != nil {
			c.log.Warn("下行帧处理失败，继续处理后续帧", "type", frame.Type, "error", err)
		}
	}
	return nil
}

// once 包一层帧 ID 去重：动作成功做完才登记，崩溃在半路时云端下次补发仍然能执行。
func (c *Connector) once(frame *protocol.Frame, action func() error) error {
	if frame.ID != "" && c.state.Seen(frame.ID) {
		c.log.Debug("补发的下行帧已处理过，跳过", "type", frame.Type, "id", frame.ID)
		return nil
	}
	err := action()
	if err == nil && frame.ID != "" {
		c.state.Remember(frame.ID)
	}
	return err
}

func (c *Connector) handleTaskNew(frame *protocol.Frame) error {
	spec, err := frame.Spec()
	if err != nil {
		c.log.Warn("task.new 内容不合契约，已丢弃", "id", frame.ID, "error", err)
		return nil
	}
	if c.runner == nil {
		return fmt.Errorf("执行器尚未启动")
	}
	c.log.Info("收到任务", "task_id", spec.TaskID, "agent", spec.Agent,
		"title", redactTaskTitle(spec.Title), "attempt", spec.Attempt)
	c.runner.Submit(spec)
	return nil
}

func (c *Connector) handleTaskInput(frame *protocol.Frame) error {
	text := strings.TrimSpace(textOf(frame.Payload["text"]))
	if text == "" {
		return nil
	}
	if err := c.runner.SendInput(frame.TaskID, text); err != nil {
		// 送达失败也要让手机端看见，否则追加指令会静默消失。
		c.log.Info("追加指令未能送达", "task_id", frame.TaskID, "error", err)
		_, appendErr := c.outbox.Append(protocol.TypeTaskProgress, frame.TaskID, map[string]any{
			"event": protocol.Event{Kind: protocol.KindLog, Text: "桌面未能接收追加指令：" + err.Error()},
		})
		return appendErr
	}
	c.log.Info("追加指令已送达", "task_id", frame.TaskID)
	return nil
}

// handleAgentsResync 重新探测一次能力，并把结果按 hello 同一套结构回给云端。
//
// 这里不重启执行器：只是让手机端尽早看到"桌面装好了 Codex"这类变化。
func (c *Connector) handleAgentsResync(respond func(*protocol.Frame) error) error {
	c.redetect()
	sync := protocol.Control(protocol.TypeAgentsSync, "agents.sync:"+protocol.NewID(), map[string]any{
		"agents": c.apiAgents(),
		"policy": c.localPolicy(),
	})
	return respond(sync)
}

// unbind 处理设备被吊销：凭据与本地待发事件一起清掉，待发事件已经属于这台不再被认的设备。
func (c *Connector) unbind(reason string) error {
	c.log.Warn("设备已被吊销，停止连接", "reason", firstNonEmpty(reason, "未给出原因"))
	if err := c.outbox.Clear(); err != nil {
		c.log.Warn("清理上行队列失败", "error", err)
	}
	if err := c.paths.RemoveDevice(); err != nil {
		c.log.Warn("清理设备凭据失败", "error", err)
	}
	return ErrRebindNeeded
}

// consumeResult 用云端返回的水位截断 outbox，并把被判失败的帧写进日志。
func (c *Connector) consumeResult(frame *protocol.Frame) {
	watermark := watermarkOf(frame.Payload["watermark"])
	if len(watermark) > 0 {
		if dropped, err := c.outbox.Truncate(watermark); err != nil {
			c.log.Warn("按水位截断上行队列失败", "error", err)
		} else if dropped > 0 {
			c.log.Debug("已按云端水位清理本地待发帧", "dropped", dropped)
		}
	}
	for _, outcome := range frameResults(frame.Payload["results"]) {
		if outcome.ok || outcome.errorMessage == "" {
			continue
		}
		c.log.Warn("服务端未接受该帧", "type", outcome.frameType, "error", outcome.errorMessage,
			"task_id", outcome.taskID, "seq", outcome.seq)
	}
}

type frameOutcome struct {
	frameType    string
	taskID       string
	errorMessage string
	ok           bool
	seq          int64
}

func frameResults(value any) []frameOutcome {
	data, err := json.Marshal(value)
	if err != nil {
		return nil
	}
	var raw []map[string]any
	if err := json.Unmarshal(data, &raw); err != nil {
		return nil
	}
	out := make([]frameOutcome, 0, len(raw))
	for _, item := range raw {
		ok, _ := item["ok"].(bool)
		out = append(out, frameOutcome{
			frameType:    textOf(item["type"]),
			taskID:       textOf(item["task_id"]),
			errorMessage: textOf(item["error"]),
			ok:           ok,
			seq:          int64Of(item["seq"]),
		})
	}
	return out
}

// watermarkOf 把 {"<task_id>": seq} 转成截断用的游标；JSON 数字在 Go 里是 float64。
func watermarkOf(value any) map[string]int64 {
	items, ok := value.(map[string]any)
	if !ok {
		return nil
	}
	out := make(map[string]int64, len(items))
	for taskID, raw := range items {
		if seq := int64Of(raw); seq > 0 {
			out[taskID] = seq
		}
	}
	return out
}

func int64Of(value any) int64 {
	switch typed := value.(type) {
	case float64:
		return int64(typed)
	case int64:
		return typed
	case int:
		return int64(typed)
	case json.Number:
		seq, err := typed.Int64()
		if err != nil {
			return 0
		}
		return seq
	case string:
		var parsed json.Number = json.Number(typed)
		seq, err := parsed.Int64()
		if err != nil {
			return 0
		}
		return seq
	default:
		return 0
	}
}

func textOf(value any) string {
	if value == nil {
		return ""
	}
	if text, ok := value.(string); ok {
		return text
	}
	return fmt.Sprint(value)
}

// redactTaskTitle 只用于日志，标题本身不含凭据，但可能被用户写成敏感内容。
func redactTaskTitle(title string) string {
	title = strings.ReplaceAll(strings.TrimSpace(title), "\n", " ")
	if len([]rune(title)) <= 40 {
		return title
	}
	return string([]rune(title)[:40]) + "…"
}
