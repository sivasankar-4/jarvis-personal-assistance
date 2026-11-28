# JARVIS project completion checklist

**SCOPE DECISION (user, 2026-11-28): this checklist is the POST-Dec-9 program.**
The Dec 9, 2026 finish line is **total computer use** — Jarvis can do anything
on his computer that he could do sitting at it himself, proven by the live
gates (browser gate + item-3 gate Dec 7, final validation Dec 8), NOT by this
checklist. Do not use this checklist as the Dec 9 definition of done, and do
not mark items complete against it until the post-Dec-9 program starts.

User-supplied project scope: 15 modules, 111 tasks, eight implementation stages.

Checklist status: **0/111 checked (0%)**. This preserves the supplied selections; it is not an assessment that the existing project has no implemented capabilities. Mark an item complete only after its acceptance criteria and verification evidence are recorded. Partial implementations remain unchecked.

Use with [the product contract](PRODUCT_CONTRACT.md) and [the dated engineering baseline](ENGINEERING_BASELINE.md). Module numbering is permanent; implementation follows the dependency-aware stages below.

## Computer interaction requirements — ownership

Expanded on 2026-11-15 from the original 101-item checklist. **Primary module:
04 — Universal Computer Use Engine.** The other modules support it. These are
roadmap requirements, not yet verified repository implementations.

| Module | Required capabilities |
| --- | --- |
| 04. Universal Computer Use Engine | Pointer movement and positioning; single-click, double-click and right-click; scrolling; drag-and-drop; keyboard input and shortcuts; automatic typing; text and file selection; window control and application switching |
| 05. Application Adapter System | Browser, Windows UI Automation, file manager and terminal interaction through supported adapters |
| 06. Persistent Computer Context Engine | Continuous screen awareness, active application tracking, visual context, reference resolution and context-aware interaction across supported applications |
| 09. Security & Permission Gateway | Sensitive information detection and masking, authorization, and privacy controls |
| 10. Verification, Recovery & Reliability | Action verification, interruption, cancellation and recovery |
| 11. Voice & Multimodal Interaction | Natural voice dictation, speech recognition, screen understanding and continuous conversation |
| 12. Desktop HUD & User Interface | Live screen display, visible pointer/action status and privacy controls |

Module 11 interprets dictation; Module 04 types into the validated application
target. Module 06 maintains observed context; Module 12 displays it. Module 09
governs capture, disclosure and action authorization; Module 10 verifies effects
and propagates interruption. Continuous observation must be user-controlled,
with visible capture state, pause/stop controls and sensitive-content masking.

## 01. Core Architecture & Foundation
0/5

The shared foundation connecting every JARVIS subsystem.
- [ ] Define stable module interfaces and shared data models
- [ ] Establish configuration, dependency management and startup lifecycle
- [ ] Create a unified event and state communication mechanism
- [ ] Remove critical circular dependencies and platform coupling
- [ ] Establish module health checks and error handling


## 02. Universal Intelligence Core
0/6

Understands natural language, intent, context and user goals.
- [ ] Reliable LLM integration and model configuration
- [ ] Intent classification and request interpretation
- [ ] Context-aware reasoning and clarification
- [ ] Tool/function selection and argument generation
- [ ] Model fallback, timeout and retry handling
- [ ] Separate reasoning from execution decisions


## 03. Agent Runtime & Orchestration
0/6

Plans and executes multi-step tasks.
- [ ] Task planning and decomposition
- [ ] Sequential and dependent action execution
- [ ] Task state machine and lifecycle
- [ ] Pause, resume, interrupt and cancellation
- [ ] Long-running task management
- [ ] Multi-step execution with checkpoints


## 04. Universal Computer Use Engine
0/14

Controls the computer across supported applications.
- [ ] Observe current screen and application state
- [ ] Pointer movement and precise positioning
- [ ] Single-click, double-click and right-click
- [ ] Vertical and horizontal scrolling
- [ ] Drag-and-drop with validated source and destination
- [ ] Keyboard input and shortcuts
- [ ] Window management, focus control and application switching
- [ ] Automatic typing, text entry and clipboard operations in validated targets
- [ ] Text selection in supported applications
- [ ] File selection, including multiple files, in supported file interfaces
- [ ] File and folder operations
- [ ] Terminal and command execution with controls
- [ ] Visual interaction and element grounding
- [ ] Verify results after every important action and honor interruption before further input


## 05. Application Adapter System
0/7

Provides a common interface for different applications.
- [ ] Define a standard application adapter contract
- [ ] Browser adapter for supported page, tab and element interaction
- [ ] Windows desktop and UI Automation adapter for supported controls
- [ ] File manager adapter for navigation, selection and file interaction
- [ ] Terminal and development tools adapter with controlled input and execution
- [ ] Extensible adapters for third-party applications
- [ ] Application detection and capability discovery

Module 05 / Task 01 implementation evidence: the browser adapter is now
[the CDP adapter](BROWSER_ADAPTER.md) (real installed Chrome via CDP, port
9223, separate Jarvis profile) — the Playwright managed-browser adapter it
replaced was deleted in task-cdp-browser @ fc60ea8. The controlled-JavaScript
capability ([CONTROLLED_JAVASCRIPT.md](CONTROLLED_JAVASCRIPT.md)) is SUPERSEDED:
its acceptance evidence (698 tests, pinned IPv4/IPv6 connections, native
network denial) was for the deleted Playwright design, not the CDP design.
Follow-up: [browser routing and conversational context](BROWSER_ROUTING_CONTEXT.md)
unifies navigation, exact media selection and action-history explanations.
Broader capability and privacy acceptance remain unchecked. This does not
claim consequential transaction support.


## 06. Persistent Computer Context Engine
0/8

Maintains awareness of what the user is currently doing.
- [ ] Track active application, window and document
- [ ] Continuous screen observation and visual context updates within authorized capture scope
- [ ] Maintain current task and user objective
- [ ] Remember recent actions and their outcomes
- [ ] Track browser tabs, pages and navigation context
- [ ] Context-aware interaction across supported applications and reference resolution such as 'that one' and 'open the second result'
- [ ] Update context after every action
- [ ] Detect context changes and stale information


## 07. Session & Task Persistence
0/6

Preserves work across interruptions and restarts.
- [ ] Persistent application sessions
- [ ] Persistent task and execution state
- [ ] Conversation-to-task context association
- [ ] Session recovery after application restart
- [ ] Safe resume without replaying completed actions
- [ ] Task history and execution timeline


## 08. Memory & Knowledge System
0/7

Learns useful preferences and retrieves relevant information.
- [ ] Short-term conversational memory
- [ ] Long-term user memory with consent
- [ ] Memory creation, updating and deletion controls
- [ ] Semantic retrieval and embeddings
- [ ] Document ingestion and knowledge indexing
- [ ] Hybrid search and RAG
- [ ] Memory relevance and retention policies


## 09. Security & Permission Gateway
0/9

Task 01 delivery: [Approval enforcement](APPROVAL_ENFORCEMENT.md) passes its
requested acceptance cases and the complete test suite (529 tests). This is
verified progress within this module; the broader module checklist items remain
unchecked pending their full scope, including application permissions and
semantic action authorization.

Task 02 delivery: [Consequential interaction authorization](CONSEQUENTIAL_AUTHORIZATION.md)
adds semantic native UI binding and verification at the effect. This remains
restricted to verifiable native forms; browser and other unsupported targets
fail closed. Validation: 585 tests and 116 subtests passed; no failures. See the
report for test evidence and remaining limitations. Module-wide items remain
unchecked.

Controls what JARVIS is allowed to do.
- [ ] Centralized tool execution authorization
- [ ] Risk-based permission classification
- [ ] Exact-action, expiring, single-use approvals
- [ ] Least-privilege application and system permissions
- [ ] Sensitive information detection and masking, including secret and credential protection
- [ ] Privacy controls for screen capture, display, model disclosure and retention, including application/window exclusions and pause/stop
- [ ] Untrusted webpage and document content isolation
- [ ] Execution audit trail
- [ ] Emergency stop and permission revocation


## 10. Verification, Recovery & Reliability
0/7

Ensures actions actually succeed and failures are recoverable.
- [ ] Precondition and postcondition verification of input targets and action outcomes
- [ ] Action failure detection
- [ ] Retry policies and idempotency
- [ ] Rollback or recovery where possible
- [ ] Interruption and cancellation propagation to active operations, preventing further input and supporting safe recovery
- [ ] Timeout and resource management
- [ ] Crash recovery and consistency checks


## 11. Voice & Multimodal Interaction
0/8

Voice-to-action reliability fixes and verification evidence are recorded in
[VOICE_ACTION_RELIABILITY.md](VOICE_ACTION_RELIABILITY.md). This bounded fix
does not mark the broader voice or conversation capabilities complete.

Makes JARVIS continuously accessible through natural interaction.
- [ ] Reliable speech recognition
- [ ] Natural voice dictation and automatic typing through Module 04, with explicit dictation mode, target validation and stop controls
- [ ] Natural and interruptible speech output
- [ ] Continuous conversation while working
- [ ] Voice command and task cancellation
- [ ] Screenshot and continuous screen understanding using authorized observations
- [ ] Multimodal context integration
- [ ] Microphone, camera and screen-observation privacy controls


## 12. Desktop HUD & User Interface
0/8

Provides a practical, professional control surface.
- [ ] Connect HUD to the real backend state
- [ ] Live screen display with sensitive-content masking and visible capture/pause state
- [ ] Live task, execution, pointer position and action status
- [ ] Active application and context display
- [ ] Approval and permission interface
- [ ] Task history and progress
- [ ] Settings, permission management and visible privacy controls for capture, masking and pause/stop
- [ ] Responsive hybrid futuristic/professional interface


## 13. Integrations & Extensibility
0/6

Connects external services and expands capabilities.
- [ ] Standardized integration/tool interface
- [ ] MCP support where appropriate
- [ ] External API integrations
- [ ] Email and messaging integrations
- [ ] Calendar and productivity integrations
- [ ] Plugin/adapter lifecycle and permission management


## 14. Evaluation, Testing & Observability
0/7

Measures whether JARVIS works reliably.
- [ ] Unit and integration test coverage
- [ ] End-to-end computer-use scenarios
- [ ] Security and authorization regression tests
- [ ] Voice and multimodal testing
- [ ] Task success and failure metrics
- [ ] Structured logs, traces and diagnostics
- [ ] Performance and resource benchmarks


## 15. Deployment, Privacy & Product Release
0/7

Makes JARVIS maintainable and usable as a real product.
- [ ] Reliable installation and startup
- [ ] Dependency and environment validation
- [ ] Data storage, retention and export controls
- [ ] Backup and restore
- [ ] Upgrade and migration strategy
- [ ] User-facing error handling and diagnostics
- [ ] Release acceptance testing and documentation


## Implementation order
The modules are the permanent project structure. We should implement them in dependency-aware stages, sometimes working on multiple modules together.
| Stage | Modules | Objective |
| --- | --- | --- |
| 1 | 01, 09, 10, 14 | Foundation, security and execution reliability |
| 2 | 02, 03 | Intelligence and agent orchestration |
| 3 | 04, 05 | Universal computer control and application adapters |
| 4 | 06, 07 | Persistent computer awareness and task continuity |
| 5 | 08 | Memory and knowledge |
| 6 | 11, 12 | Voice, multimodal interaction and HUD |
| 7 | 13 | External integrations |
| 8 | 15 | Deployment and release readiness |
