-- 手机端可以远程批准/拒绝一个停在 awaiting_approval 的任务。决定要留在事件账本里，
-- 设备重连时由库里重新推导成 task.approve / task.deny 帧，而不是只发一条易失的推送。
ALTER TABLE bridge.task_events DROP CONSTRAINT task_events_kind_check;
ALTER TABLE bridge.task_events
    ADD CONSTRAINT task_events_kind_check CHECK (kind IN ('state','message','reasoning_summary',
                      'tool_call','tool_output','file_change','usage','artifact','question',
                      'answer','error','log','decision'));
