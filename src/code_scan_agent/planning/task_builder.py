"""Build scan tasks from discovered interface records."""

from __future__ import annotations

from dataclasses import dataclass

from code_scan_agent.models import InterfaceRecord, ScanTask, TaskTarget


@dataclass(slots=True)
class TaskBuilder:
    """Expand discovered interfaces into stable per-interface scan tasks."""

    def build(
        self,
        scan_id: str,
        interfaces: list[InterfaceRecord],
        requested_categories: list[str],
    ) -> list[ScanTask]:
        del scan_id  # Reserved for future stable task-id namespacing.

        categories = _normalise_categories(requested_categories)
        tasks: list[ScanTask] = []
        ordered_interfaces = sorted(
            interfaces,
            key=lambda item: (item.file_path, item.line, item.method, item.path, item.interface_id),
        )

        for index, interface in enumerate(ordered_interfaces, start=1):
            tasks.append(
                ScanTask(
                    task_id=f"task-{index:04d}",
                    interface_id=interface.interface_id,
                    requested_categories=list(categories),
                    target=TaskTarget(
                        method=interface.method,
                        path=interface.path,
                        file_path=interface.file_path,
                        line=interface.line,
                    ),
                    status="pending",
                )
            )
        return tasks


def _normalise_categories(values: list[str]) -> list[str]:
    categories: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        categories.append(cleaned)
    if not categories:
        raise ValueError("requested_categories must not be empty")
    return categories
