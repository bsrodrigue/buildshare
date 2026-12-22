# BuildShare for Android

Open this directory in Android Studio or use the checked-in Gradle wrapper. Install JDK 17 or 21, Android SDK 35 and build tools 34.0.0. Set `ANDROID_HOME` or configure `local.properties`.

```sh
./gradlew assembleDebug testDebugUnitTest lintDebug
./gradlew installDebug
./gradlew assembleRelease
```

The debug APK is at `app/build/outputs/apk/debug/app-debug.apk`. The optimized unsigned APK is at `app/build/outputs/apk/release/app-release-unsigned.apk`. R8 and resource shrinking are enabled for release. Use Android Studio’s signed APK workflow with the original application signing key to distribute upgrades. Verify that version code 2 is higher than your deployed version.

The package remains `com.buildshare`. Existing Expo credentials and preferences are not migrated. Enter the server URL and sign in again. Release builds require HTTPS. QR setup uses the Google Play services scanner, with manual entry available on all devices.

## Client workflow

- **Projects** opens applications and their release history. Administrators can manage membership, edit project details and assign release tags.
- **Upload APK** uses the system document picker. Review the parsed package and version. When the signing certificate changes, choose a separate application or explicitly replace the correct signature.
- **Activity** lists processing jobs. Refresh to check progress, resume review of an analyzed APK, cancel a pending job or open a completed build.
- **Feedback** supports drafts, publication, discussion, resolution and reopening.
- **Inbox** groups invitations and notifications. **Account** shows the configured server and sign-out action.

The client uses Android Keystore to protect the refresh token. Downloads use the system save dialog. The app requests no broad filesystem or package installation permissions. The interface follows the system theme and includes English and French resources. Some status labels and server messages use their original API language.

WorkManager schedules transfers when connected. Each upload keeps its idempotency key through retries. Downloads are staged in the app cache and checked against the expected SHA-256 and size before export. Allow enough free space for the temporary copy. Long transfers remain subject to Android background execution limits.

Safe HTTP operations retry temporary connection failures and HTTP 408, 429, 502, 503 and 504 up to three times with jitter. Numeric Retry-After delays up to 30 seconds are honored. WorkManager can retry a temporary transfer failure twice more. Project creation, invitations and other non-idempotent writes require user review after an uncertain result.

## Testing

JVM tests exercise URL validation, resolution choices, session refresh and file transfer against a local mock HTTP server. For a device check, sign in, create a project, upload the debug APK, refresh Activity and save the resulting build. Repeat the upload to check duplicate handling. Verify member permissions with a second account.
