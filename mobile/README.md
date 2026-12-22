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
- **Activity** lists processing jobs. Refresh to check progress and tap a completed build to open its application.
- **Feedback** supports drafts, publication, discussion, resolution and reopening.
- **Inbox** groups invitations and notifications. **Account** shows the configured server and sign-out action.

The client uses Android Keystore to protect the refresh token. Downloads use the system save dialog. The app requests no broad filesystem or package installation permissions. The interface follows the system theme and includes English and French resources. Some status labels and server messages use their original API language.

## Testing

JVM tests exercise URL validation, resolution choices, session refresh and file transfer against a local mock HTTP server. For a device check, sign in, create a project, upload the debug APK, refresh Activity and save the resulting build. Repeat the upload to check duplicate handling. Verify member permissions with a second account.
