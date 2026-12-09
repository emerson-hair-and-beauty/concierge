# Engineering Principles & Code Quality Standards

These principles govern all code written, modified, or refactored in this project. They are intended to ensure that the codebase remains modular, maintainable, readable, extensible, and predictable as it grows.

## 1. Modularity and Separation of Concerns

1. Every module should have a clearly defined responsibility.
2. A module should encapsulate a coherent piece of functionality rather than becoming a dumping ground for unrelated logic.
3. Separate business logic, data access, presentation, validation, orchestration, and infrastructure concerns.
4. Avoid placing unrelated functionality in the same file, class, or function.
5. Modules should expose clear interfaces and hide unnecessary implementation details.
6. Prefer composition of smaller, focused components over large components that handle multiple responsibilities.
7. Avoid circular dependencies. Dependencies should flow in a deliberate, predictable direction.
8. Keep modules loosely coupled and highly cohesive.
9. A change to one feature should not require unrelated parts of the application to change.

## 2. DRY (Don't Repeat Yourself)

1. Never duplicate substantial blocks of logic when a shared implementation is appropriate.
2. Identify repeated logic and consider extracting it into reusable functions, modules, services, or components.
3. Maintain a single source of truth for shared business rules, configuration, constants, and validation logic.
4. Avoid maintaining multiple implementations of the same calculation, transformation, or business rule.
5. Reuse existing utilities and abstractions before introducing new ones.
6. Do not create abstractions prematurely. Two pieces of code that look similar are not necessarily expressing the same underlying concept.
7. Prefer a small amount of intentional duplication over a premature abstraction that introduces unnecessary coupling.

## 3. Function and Component Design

1. Every function should have one clear, understandable responsibility.
2. Keep functions reasonably small. Extract internal steps when doing so improves comprehension or enables reuse.
3. Avoid functions with excessive parameters. Group related parameters into meaningful objects where appropriate.
4. Avoid deeply nested conditionals. Use guard clauses, early returns, and extracted functions to simplify control flow.
5. Functions should have predictable inputs and outputs.
6. Avoid hidden side effects. Functions that modify external state should make this behavior explicit.
7. UI components should focus on presentation and interaction rather than containing substantial business logic.
8. Avoid excessively generic components with numerous configuration options when simpler, purpose-specific components would be clearer.

## 4. Readability and Naming

1. Write code for human comprehension first, machine execution second.
2. Use descriptive names that communicate intent and responsibility.
3. Avoid ambiguous abbreviations, unexplained acronyms, and meaningless names such as `data`, `result`, `temp`, or `helper` when more descriptive alternatives exist.
4. Use consistent naming conventions throughout the project.
5. Prefer straightforward implementations over clever or unnecessarily sophisticated solutions.
6. Avoid excessively long expressions. Break complicated operations into named intermediate steps.
7. Use comments to explain WHY something is done, not merely restate WHAT the code does.
8. Remove outdated, redundant, misleading, or unnecessary comments.
9. Ensure file and directory names accurately reflect their contents and responsibilities.

## 5. Architecture and Dependency Management

1. Respect the established project architecture and existing conventions.
2. Do not introduce new architectural patterns, frameworks, libraries, or abstractions without a clear justification.
3. Keep business rules independent of infrastructure wherever practical.
4. Centralize configuration and avoid scattering hardcoded values throughout the codebase.
5. Use dependency injection or explicit dependency passing where it improves testability and reduces coupling.
6. Avoid unnecessary dependencies. Prefer existing project capabilities when they adequately solve the problem.
7. Define clear boundaries between internal modules and external services.
8. Handle external service integrations through dedicated interfaces or adapters where appropriate.

## 6. Error Handling and Defensive Programming

1. Handle errors explicitly and at the appropriate architectural boundary.
2. Never silently swallow errors.
3. Avoid using exceptions as ordinary control flow.
4. Provide meaningful error messages that communicate what failed and, where appropriate, how to investigate it.
5. Validate external inputs at system boundaries.
6. Never assume external APIs, databases, user inputs, or third-party services will always return valid data.
7. Avoid excessive defensive checks for conditions that are already guaranteed by the application's internal contracts.
8. Preserve useful error context when propagating errors.

## 7. Type Safety and Data Integrity

1. Use the project's type system consistently and effectively.
2. Avoid `any`, unsafe type assertions, and equivalent escape hatches unless absolutely necessary.
3. Define explicit interfaces, schemas, or types for important domain objects and external data structures.
4. Avoid duplicating type definitions across modules.
5. Keep data contracts consistent between application layers.
6. Prefer explicit, predictable data transformations over implicit conversions.
7. Validate untrusted data before allowing it into core business logic.

## 8. Testing and Reliability

1. Write tests for important business logic, edge cases, and critical system behavior.
2. Prefer unit tests for isolated logic and integration tests for interactions between modules.
3. Tests should verify observable behavior rather than implementation details.
4. Avoid duplicating production logic inside tests.
5. Ensure bug fixes include regression tests where practical.
6. Do not modify or remove tests merely to make an implementation pass.
7. Run relevant tests after modifying existing functionality.
8. Treat failing tests as issues to investigate, not obstacles to bypass.

## 9. Codebase Hygiene

1. Remove unused imports, variables, functions, dependencies, and dead code.
2. Avoid leaving commented-out code in the codebase.
3. Avoid unnecessary files, folders, abstractions, and layers.
4. Keep files focused and reasonably sized. Split them when their responsibilities become difficult to understand or maintain.
5. Avoid creating multiple competing implementations of the same feature.
6. Maintain consistent formatting and linting conventions.
7. Avoid introducing technical debt without explicitly understanding and documenting the trade-off.
8. Do not leave unfinished implementations, placeholder logic, or unexplained TODOs.

## 10. Change Management

1. Before modifying code, inspect the relevant existing implementation and understand its dependencies.
2. Prefer modifying and extending existing functionality over creating parallel implementations.
3. Make the smallest coherent change that solves the problem.
4. Avoid unrelated refactoring when implementing a feature or fixing a bug.

## 11. The Behaviour Manifest

1. Everything that shapes how the AI behaves lives in `app/core/behaviour/`, one file for each part: the models (`ai_models.py`), the limits (`limits.py`), the switches (`switches.py`), the voice rules (`voice_rules.py`), and every prompt that a model reads (`prompts/`, one file for each reader).
2. Put each new prompt, model choice, limit, switch, or voice rule in the file for its part. Never write it in the module that uses it.
3. Import each name from its own file, for example `from app.core.behaviour.limits import MAX_QUESTIONS`. Never copy a value or a text into a module.
4. A template has `{names}` that the calling code fills in with `.format()`. The code that builds data for a prompt (the guest's situation, the chat, a tool result) stays in its own module.
5. Knowledge stays with its own code: Mrs Eve's decision states and guards, the blog, and the quiz answer tables. `app/core/behaviour/__init__.py` says where each one is.
6. No file in `app/core/behaviour/` imports from the app.
7. When you move or change a prompt, keep its history comments with it. To prove that a move changed no text, compare every prompt, and sample prompts filled in for test guests, before and after the move. Also compare the writer's version stamp (`scripts/review/prompt_version.py`).
8. `tests/test_behaviour.py` checks rules 2, 3 and 6. Do not weaken it to make a change pass.

## 12. Tool-First Feature Design

1. When adding a new capability or behaviour to the concierge, always evaluate first whether it belongs in its own tool (`app/chat/tools/<name>/tool.py`) rather than tweaking existing tools, adding special-case branches to the turn loop, or hard-coding message rules.
2. Prefer a new, single-purpose tool whenever the capability has its own responsibility, inputs, validation rules, or failure mode (for example summarizing a profile, updating a curl profile, or handling follow-up questions on an existing routine). Modify an existing tool only when fixing a bug or changing that tool's own core responsibility.
3. Keep tools composable rather than coupling them together: a tool solves one clear job, reuses shared domain logic (`app/chat/knowledge/`, `app/chat/situation/read.py`, `app/core/`), and lets the loop model decide when to call it instead of hard-coding phrase or chip checks.
4. Every chat tool must follow the contract enforced by `tests/tools/test_tool_boundaries.py` (`docs/REBUILD_PLAN.md`, section 8.2):
   - Define its own `Input` and `Output` Pydantic models and `async def run(inp: Input, ctx: TurnContext)` in `app/chat/tools/<name>/tool.py`, and register it in `app/chat/tools/registry.py`.
   - Import only from `app.core`, `app.chat.models`, `app.chat.knowledge`, `app.chat.situation.read`, and its own folder — never another tool, turn code, `app.chat.situation.write`, or the raw Supabase client.
   - Return structured data (and an `error` field when something does not fit) without raising to the loop or writing directly to the database; all database writes stay in the harness (`app/chat/turn/harness.py`).
