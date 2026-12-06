两个明确的要点

**1. 本体路径当前的真实能力**

方案已经写明当前使用 `EmptyOntologyClient`，不发起远程调用。

**2. 大脑如何实时看到规划结果**

方案规定：

- `message:stream` 通过 SSE 推送中间 Artifact。
- `message:send` 等待最终结果。

因此，如果要求大脑实时看到规划结果，应使用现有流式订阅机制；