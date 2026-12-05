import 'package:material_ui/material_ui.dart';
import '../theme/mh_theme.dart';

class TaskItem {
  final String taskId;
  final String title;
  final String state;
  final String detail;
  final bool waitingApproval;
  final String? pendingStepId;
  final DateTime updatedAt;

  const TaskItem({
    required this.taskId,
    required this.title,
    required this.state,
    required this.detail,
    this.waitingApproval = false,
    this.pendingStepId,
    required this.updatedAt,
  });

  TaskItem copyWith({
    String? state,
    String? detail,
    bool? waitingApproval,
    String? pendingStepId,
    DateTime? updatedAt,
  }) {
    return TaskItem(
      taskId: taskId,
      title: title,
      state: state ?? this.state,
      detail: detail ?? this.detail,
      waitingApproval: waitingApproval ?? this.waitingApproval,
      pendingStepId: pendingStepId ?? this.pendingStepId,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }
}

/// Phase 7: Task Center showing queued/running/completed tasks & L2/L3 approvals.
class TaskCenterScreen extends StatelessWidget {
  final List<TaskItem> tasks;
  final void Function(String taskId, String? stepId, bool approved) onApproval;
  final ValueChanged<String> onCancelTask;

  const TaskCenterScreen({
    super.key,
    required this.tasks,
    required this.onApproval,
    required this.onCancelTask,
  });

  @override
  Widget build(BuildContext context) {
    if (tasks.isEmpty) {
      return ListView(
        padding: const EdgeInsets.all(16),
        children: const [
          MhSurfaceCard(
            padding: EdgeInsets.all(24),
            child: Column(
              children: [
                Icon(Icons.checklist_rtl, size: 40, color: MhTheme.mutedGrey),
                SizedBox(height: 12),
                Text(
                  'No Active Tasks',
                  style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                ),
                SizedBox(height: 6),
                Text(
                  'Voice commands and AI multi-step plans will appear here with live step progress and approval prompts.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: MhTheme.mutedGrey),
                ),
              ],
            ),
          ),
        ],
      );
    }

    return ListView.builder(
      padding: const EdgeInsets.all(16),
      itemCount: tasks.length,
      itemBuilder: (context, idx) {
        final t = tasks[idx];
        return Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: MhSurfaceCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        t.title,
                        style: const TextStyle(
                            fontWeight: FontWeight.w700, fontSize: 15),
                      ),
                    ),
                    Chip(label: Text(t.state.toUpperCase())),
                  ],
                ),
                const SizedBox(height: 6),
                Text(t.detail, style: const TextStyle(color: MhTheme.mutedGrey)),
                if (t.waitingApproval) ...[
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: () =>
                              onApproval(t.taskId, t.pendingStepId, true),
                          icon: const Icon(Icons.check),
                          label: const Text('Approve'),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: OutlinedButton.icon(
                          onPressed: () =>
                              onApproval(t.taskId, t.pendingStepId, false),
                          icon: const Icon(Icons.close),
                          label: const Text('Decline'),
                        ),
                      ),
                    ],
                  ),
                ] else if (t.state == 'executing' ||
                    t.state == 'understanding') ...[
                  const SizedBox(height: 10),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed: () => onCancelTask(t.taskId),
                      icon: const Icon(Icons.stop_circle_outlined),
                      label: const Text('Stop Task'),
                    ),
                  ),
                ],
              ],
            ),
          ),
        );
      },
    );
  }
}
