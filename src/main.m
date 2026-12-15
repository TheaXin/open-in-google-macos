#import <Cocoa/Cocoa.h>
#import <unistd.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

static NSArray<NSString *> *formats(void) {
    return @[@"doc", @"docx", @"csv", @"xls", @"xlsx", @"ppt", @"pptx"];
}

static NSString *localized(NSString *english, NSString *chinese) {
    return [NSLocale.preferredLanguages.firstObject hasPrefix:@"zh"] ? chinese : english;
}

static void message(NSString *text) {
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"Open in Google for macOS";
    alert.informativeText = text;
    [NSApp activateIgnoringOtherApps:YES];
    [alert runModal];
}

@interface Launcher : NSObject <NSApplicationDelegate>
@property(nonatomic) NSInteger pending;
@property(nonatomic, strong) NSStatusItem *status;
@end

@implementation Launcher
// The engine emits fixed, non-sensitive phase names. Keep errors separate.
- (NSString *)readProgress:(NSFileHandle *)handle {
    NSDictionary *titles = @{
        @"waiting": localized(@" Waiting…", @" 排队中…"),
        @"checking": localized(@" Checking…", @" 正在检查…"),
        @"uploading": localized(@" Uploading…", @" 正在上传…"),
        @"opening": localized(@" Opening…", @" 正在打开…")
    };
    NSMutableString *errors = [NSMutableString string];
    int fd = dup(handle.fileDescriptor);
    FILE *stream = fd >= 0 ? fdopen(fd, "r") : NULL;
    if (!stream) {
        if (fd >= 0) close(fd);
        [handle readDataToEndOfFile];
        return nil;
    }
    char line[4096];
    while (fgets(line, sizeof(line), stream)) {
        @autoreleasepool {
            NSString *text = [NSString stringWithUTF8String:line];
            if ([text hasPrefix:@"OIG_PROGRESS "]) {
                NSString *phase = [[text substringFromIndex:@"OIG_PROGRESS ".length]
                    stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
                NSString *title = titles[phase];
                if (title) dispatch_async(dispatch_get_main_queue(), ^{
                    self.status.button.title = title;
                });
            } else if (text && errors.length < 1500) {
                [errors appendString:text];
            }
        }
    }
    fclose(stream);
    return errors;
}

- (BOOL)applicationShouldOpenUntitledFile:(NSApplication *)app {
    if (!self.pending) {
        message(localized(@"Use Finder → Quick Actions → Open in Google to upload a Word, CSV, Excel or PowerPoint file to Google Drive. Changes stay in the cloud.",
                          @"在访达右键选择「快速操作 → Open in Google」，将 Word、CSV、Excel 或 PowerPoint 文件上传至 Google 云端硬盘。编辑只保存到云端。"));
        if (!self.pending) [app terminate:nil];
    }
    return NO;
}

- (void)application:(NSApplication *)app openURLs:(NSArray<NSURL *> *)urls {
    NSMutableArray *paths = [NSMutableArray array];
    for (NSURL *url in urls) {
        if (url.isFileURL && [formats() containsObject:url.pathExtension.lowercaseString])
            [paths addObject:url.path];
    }
    if (!paths.count) {
        message(localized(@"Choose a Word, CSV, Excel or PowerPoint file.",
                          @"请选择 Word、CSV、Excel 或 PowerPoint 文件。"));
        if (!self.pending) [app terminate:nil];
        return;
    }

    if (!self.status) {
        self.status = [NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
        self.status.button.image = [NSImage imageWithSystemSymbolName:@"icloud.and.arrow.up"
            accessibilityDescription:localized(@"Opening in Google Drive", @"正在 Google 云端硬盘中打开")];
        self.status.button.title = localized(@" Preparing…", @" 正在准备…");
        self.status.button.imagePosition = NSImageLeft;
        self.status.button.toolTip = @"Open in Google for macOS";
    }
    self.pending += 1;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSTask *task = [NSTask new];
        task.executableURL = [NSURL fileURLWithPath:@"/usr/bin/python3"];
        NSString *engine = [NSBundle.mainBundle pathForResource:@"engine" ofType:@"py"];
        task.arguments = [@[@"-I", @"-B", engine ?: @"", @"--progress", @"--"] arrayByAddingObjectsFromArray:paths];
        task.standardInput = NSFileHandle.fileHandleWithNullDevice;
        task.standardOutput = NSFileHandle.fileHandleWithNullDevice;
        NSPipe *errors = [NSPipe pipe];
        task.standardError = errors;
        BOOL started = engine != nil && [task launchAndReturnError:nil];
        NSString *detail = nil;
        if (started) {
            detail = [self readProgress:errors.fileHandleForReading];
            [task waitUntilExit];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!started || task.terminationStatus != 0) {
                NSString *fallback = localized(@"Unable to open the file. Check the network and run Install.command to verify setup.",
                                               @"无法打开文件。请检查网络并运行 Install.command 验证设置。");
                message(detail.length && detail.length < 1500 ? detail : fallback);
            }
            self.pending -= 1;
            if (!self.pending) [app terminate:nil];
        });
    });
}
@end

static NSURL *currentApp(UTType *type) {
    return [NSWorkspace.sharedWorkspace URLForApplicationToOpenContentType:type];
}

static BOOL sameApp(NSURL *a, NSURL *b) {
    return [a.URLByResolvingSymlinksInPath.path isEqualToString:b.URLByResolvingSymlinksInPath.path];
}

// Let macOS display any required user confirmation, then read the actual result.
static BOOL setApp(UTType *type, NSURL *target) {
    __block BOOL done = NO;
    [NSWorkspace.sharedWorkspace setDefaultApplicationAtURL:target
        toOpenContentType:type completionHandler:^(NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (error) fprintf(stderr, "%s\n", error.localizedDescription.UTF8String);
                done = YES;
            });
        }];
    while (!done)
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
    for (int i = 0; i < 30; ++i) {
        if (sameApp(currentApp(type), target)) return YES;
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
    }
    return NO;
}

static int associations(NSArray<NSString *> *args) {
    BOOL restore = [args[1] isEqualToString:@"--restore"];
    BOOL status = [args[1] isEqualToString:@"--status"];
    NSArray *requested = (restore || status) ? formats() :
        [args subarrayWithRange:NSMakeRange(2, args.count - 2)];
    for (NSString *ext in requested)
        if (![formats() containsObject:ext]) {
            fprintf(stderr, "Invalid format / 无效的扩展名 %s\n", ext.UTF8String);
            return 2;
        }
    NSURL *app = NSBundle.mainBundle.bundleURL;
    NSString *folder = [NSHomeDirectory() stringByAppendingPathComponent:
        @"Library/Application Support/Open in Google for macOS"];
    NSString *record = [folder stringByAppendingPathComponent:@"previous-defaults.plist"];
    NSFileManager *fm = NSFileManager.defaultManager;
    NSMutableDictionary *saved = [NSMutableDictionary dictionaryWithContentsOfFile:record];
    if (!saved && [fm fileExistsAtPath:record] && !status) {
        fprintf(stderr, "Unreadable settings / 无法读取设置 %s\n", record.UTF8String);
        return 1;
    }
    if (!saved) saved = [NSMutableDictionary dictionary];
    BOOL ok = YES;
    BOOL changed = NO;
    for (NSString *ext in requested) {
        UTType *type = [UTType typeWithFilenameExtension:ext];
        if (!type) { ok = NO; continue; }
        NSURL *before = currentApp(type);
        printf(".%-5s %s\n", ext.UTF8String, before.path.UTF8String ?: "—");
        if (status) continue;
        NSURL *target = app;
        if (restore) {
            // Don't undo subsequent changes made by the user.
            if (!sameApp(before, app)) {
                if (saved[ext]) {
                    [saved removeObjectForKey:ext];
                    changed = YES;
                }
                continue;
            }
            NSString *path = saved[ext];
            if (!path || ![path isKindOfClass:NSString.class] || !path.length) {
                fprintf(stderr, ".%s: No previous app. Choose a default in Finder → Get Info → Open With → Change All, then retry.\n"
                                "没有可恢复的原应用，请在访达「显示简介 → 打开方式 → 全部更改」中另选默认应用后重试。\n",
                        ext.UTF8String);
                ok = NO;
                continue;
            }
            target = [NSURL fileURLWithPath:path];
            if (!path.isAbsolutePath || ![NSBundle bundleWithURL:target].executableURL || sameApp(target, app)) {
                fprintf(stderr, "Missing original app / 找不到原应用 %s\n", path.UTF8String);
                ok = NO;
                continue;
            }
        } else {
            if (sameApp(before, app)) continue;
            // Save before each change so interruptions cannot lose the original.
            saved[ext] = before.path ?: @"";
            if (![saved writeToFile:record atomically:YES]) {
                fprintf(stderr, "Cannot save defaults / 无法保存原设置\n");
                return 1;
            }
        }
        if (!setApp(type, target)) {
            fprintf(stderr, ".%s unchanged / 未能确认更改\n", ext.UTF8String);
            ok = NO;
        } else {
            printf("  → %s\n", target.path.UTF8String);
            if (restore) {
                [saved removeObjectForKey:ext];
                changed = YES;
            }
        }
    }
    if (changed && ![saved writeToFile:record atomically:YES]) {
        fprintf(stderr, "Could not clear previous defaults / 未能清除原默认设置记录\n");
        return 1;
    }
    return ok ? 0 : 1;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        (void)argv;
        NSArray<NSString *> *args = NSProcessInfo.processInfo.arguments;
        if (argc == 2 && [args[1] isEqualToString:@"--trash-quick-action"]) {
            NSString *path = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Services/Open in Google.workflow"];
            NSFileManager *fm = NSFileManager.defaultManager;
            if (![fm fileExistsAtPath:path]) return 0;
            NSString *source = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"Open in Google.workflow"];
            if ([fm destinationOfSymbolicLinkAtPath:path error:nil] ||
                ![fm contentsEqualAtPath:path andPath:source]) {
                fprintf(stderr, "Modified Quick Action. Review it manually. / 快速操作有改动，请手动检查。\n");
                return 1;
            }
            return [fm trashItemAtURL:[NSURL fileURLWithPath:path] resultingItemURL:nil error:nil] ? 0 : 1;
        }
        if (argc == 2 && [args[1] isEqualToString:@"--trash-installed-app"]) {
            NSURL *url = NSBundle.mainBundle.bundleURL;
            NSString *installed = [NSHomeDirectory() stringByAppendingPathComponent:
                @"Applications/Open in Google for macOS.app"];
            if (![url.path isEqualToString:installed]) return 2;
            NSError *error = nil;
            if (![NSFileManager.defaultManager trashItemAtURL:url resultingItemURL:nil error:&error]) {
                fprintf(stderr, "%s\n", error.localizedDescription.UTF8String);
                return 1;
            }
            return 0;
        }
        if (argc >= 2 && [@[@"--configure", @"--restore", @"--status"] containsObject:args[1]])
            return associations(args);
        __attribute__((objc_precise_lifetime)) Launcher *delegate = [Launcher new];
        NSApplication *app = NSApplication.sharedApplication;
        app.delegate = delegate;
        [app run];
        return 0;
    }
}
