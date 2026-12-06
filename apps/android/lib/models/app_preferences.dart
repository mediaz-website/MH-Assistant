class AppPreferences {
  // Display & Font
  final bool darkMode;
  final bool largeTargets;
  final double textScale;
  final bool showQuickActions;
  final bool showRecentComputers;

  // Remote & Input
  final bool showOnScreenCursor;
  final double cursorScale;
  final bool defaultTouchOn;
  final bool defaultTouchpadOn;
  final bool defaultTypingOn;

  // Voice, Language & Commands
  final bool enableVoiceControl;
  final bool enableTextCommands;
  final bool enableTtsReply;
  final String voiceLanguage; // 'auto' | 'hi-IN' | 'en-IN'
  final bool confirmRiskyCommands;

  // Power & Sections Visibility
  final bool showPowerButtons;
  final bool showInstalledAppsShortcut;
  final bool showTaskCenterShortcut;

  const AppPreferences({
    this.darkMode = true,
    this.largeTargets = false,
    this.textScale = 1.0,
    this.showQuickActions = true,
    this.showRecentComputers = true,
    this.showOnScreenCursor = true,
    this.cursorScale = 1.0,
    this.defaultTouchOn = true,
    this.defaultTouchpadOn = false,
    this.defaultTypingOn = false,
    this.enableVoiceControl = true,
    this.enableTextCommands = true,
    this.enableTtsReply = true,
    this.voiceLanguage = 'auto',
    this.confirmRiskyCommands = true,
    this.showPowerButtons = true,
    this.showInstalledAppsShortcut = true,
    this.showTaskCenterShortcut = true,
  });

  AppPreferences copyWith({
    bool? darkMode,
    bool? largeTargets,
    double? textScale,
    bool? showQuickActions,
    bool? showRecentComputers,
    bool? showOnScreenCursor,
    double? cursorScale,
    bool? defaultTouchOn,
    bool? defaultTouchpadOn,
    bool? defaultTypingOn,
    bool? enableVoiceControl,
    bool? enableTextCommands,
    bool? enableTtsReply,
    String? voiceLanguage,
    bool? confirmRiskyCommands,
    bool? showPowerButtons,
    bool? showInstalledAppsShortcut,
    bool? showTaskCenterShortcut,
  }) {
    return AppPreferences(
      darkMode: darkMode ?? this.darkMode,
      largeTargets: largeTargets ?? this.largeTargets,
      textScale: textScale ?? this.textScale,
      showQuickActions: showQuickActions ?? this.showQuickActions,
      showRecentComputers: showRecentComputers ?? this.showRecentComputers,
      showOnScreenCursor: showOnScreenCursor ?? this.showOnScreenCursor,
      cursorScale: cursorScale ?? this.cursorScale,
      defaultTouchOn: defaultTouchOn ?? this.defaultTouchOn,
      defaultTouchpadOn: defaultTouchpadOn ?? this.defaultTouchpadOn,
      defaultTypingOn: defaultTypingOn ?? this.defaultTypingOn,
      enableVoiceControl: enableVoiceControl ?? this.enableVoiceControl,
      enableTextCommands: enableTextCommands ?? this.enableTextCommands,
      enableTtsReply: enableTtsReply ?? this.enableTtsReply,
      voiceLanguage: voiceLanguage ?? this.voiceLanguage,
      confirmRiskyCommands: confirmRiskyCommands ?? this.confirmRiskyCommands,
      showPowerButtons: showPowerButtons ?? this.showPowerButtons,
      showInstalledAppsShortcut:
          showInstalledAppsShortcut ?? this.showInstalledAppsShortcut,
      showTaskCenterShortcut:
          showTaskCenterShortcut ?? this.showTaskCenterShortcut,
    );
  }
}
