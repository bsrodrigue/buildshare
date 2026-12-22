package com.buildshare

import android.content.res.Configuration
import androidx.core.view.WindowCompat
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.*
import androidx.activity.addCallback
import androidx.activity.result.contract.ActivityResultContracts.*
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.google.android.material.appbar.MaterialToolbar
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.google.android.material.snackbar.Snackbar
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import org.json.JSONObject
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity() {
    lateinit var api: Api
    private lateinit var toolbar: MaterialToolbar
    private lateinit var nav: BottomNavigationView
    private lateinit var progress: LinearProgressIndicator
    private lateinit var scroll: ScrollView
    lateinit var body: LinearLayout
    private val worker = Executors.newSingleThreadExecutor()
    private val history = mutableListOf<() -> Unit>()
    private var busy = false
    private var project = 0
    private var artifact = 0
    private val pick = registerForActivityResult(OpenDocument()) { uri ->
        if (uri != null) runTask({ api.upload(project) { requireNotNull(contentResolver.openInputStream(uri)) } }) { review(it) }
    }
    private val save = registerForActivityResult(CreateDocument("application/vnd.android.package-archive")) { uri ->
        if (uri != null) runTask({ api.download(artifact) { requireNotNull(contentResolver.openOutputStream(uri,"wt")) } }) { note(getString(R.string.apk_saved)) }
    }
    fun upload(id: Int) {
        project = id
        pick.launch(arrayOf("*/*"))
    }
    fun download(id: Int) {
        artifact = id
        save.launch("build-$id.apk")
    }
    override fun onSaveInstanceState(out: Bundle) {
        out.putInt("tab", nav.selectedItemId)
        out.putInt("project", project)
        out.putInt("artifact", artifact)
        super.onSaveInstanceState(out)
    }
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val light = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK != Configuration.UI_MODE_NIGHT_YES
        WindowCompat.getInsetsController(window,window.decorView).apply {
            isAppearanceLightStatusBars = light
            isAppearanceLightNavigationBars = light
        }
        project = state?.getInt("project") ?: 0
        artifact = state?.getInt("artifact") ?: 0
        api = Api(Session(applicationContext))
        val root = column()
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        toolbar = MaterialToolbar(this)
        progress = LinearProgressIndicator(this).apply { isIndeterminate = true; visibility = View.INVISIBLE }
        body = column(20)
        scroll = ScrollView(this).apply { addView(body) }
        nav = BottomNavigationView(this).apply {
            menu.add(0,1,0,getString(R.string.projects)).setIcon(R.drawable.projects)
            menu.add(0,2,1,getString(R.string.activity)).setIcon(R.drawable.activity)
            menu.add(0,3,2,getString(R.string.inbox)).setIcon(R.drawable.inbox)
            menu.add(0,4,3,getString(R.string.account)).setIcon(R.drawable.account)
            setOnItemSelectedListener { if (busy) false else { rootPage(it.itemId); true } }
        }
        root.addView(toolbar)
        root.addView(progress)
        root.addView(scroll, LinearLayout.LayoutParams(-1,0,1f))
        root.addView(nav)
        setContentView(root)
        onBackPressedDispatcher.addCallback(this) {
            if (!busy) {
                if (!api.session.signedIn) finish()
                else if (history.size > 1) back()
                else if (nav.selectedItemId != 1) rootPage(1)
                else finish()
            }
        }
        if (api.session.signedIn) rootPage(state?.getInt("tab",1) ?: 1) else login()
    }

    override fun onDestroy() {
        worker.shutdownNow()
        super.onDestroy()
    }

    fun rootPage(item: Int) {
        history.clear()
        nav.menu.findItem(item).isChecked = true
        push {
            when (item) {
                1 -> projects()
                2 -> activityFeed()
                3 -> inbox()
                else -> account()
            }
        }
    }
    fun push(screen: () -> Unit) {
        if (busy) return
        history.add(screen)
        screen()
    }
    fun refresh() = history.last().invoke()
    fun back() {
        if (busy) return
        if (history.size > 1) history.removeAt(history.lastIndex)
        refresh()
    }
    fun page(title: String) {
        body.removeAllViews()
        body.setPadding(dp(20),dp(16),dp(20),dp(20))
        scroll.scrollTo(0,0)
        toolbar.visibility = if (title.isEmpty()) View.GONE else View.VISIBLE
        toolbar.title = title
        toolbar.menu.clear()
        toolbar.navigationIcon = null
        if (history.size > 1) {
            toolbar.setNavigationIcon(R.drawable.back)
            toolbar.navigationContentDescription = getString(R.string.back)
            toolbar.setNavigationOnClickListener { back() }
        }
        nav.visibility = if (api.session.signedIn) View.VISIBLE else View.GONE
        if (api.session.signedIn && title != getString(R.string.review_apk)) toolbar.menu.add(getString(R.string.refresh)).setIcon(R.drawable.refresh).apply {
            setShowAsAction(android.view.MenuItem.SHOW_AS_ACTION_ALWAYS)
            setOnMenuItemClickListener { if (!busy) refresh(); true }
        }
    }

    fun <T> runTask(work: () -> T, done: (T) -> Unit) {
        if (busy) return
        currentFocus?.let { WindowCompat.getInsetsController(window,it).hide(WindowInsetsCompat.Type.ime()) }
        busy = true
        progress.visibility = View.VISIBLE
        worker.execute {
            val result = runCatching(work)
            runOnUiThread {
                if (isDestroyed || isFinishing) return@runOnUiThread
                busy = false
                progress.visibility = View.INVISIBLE
                result.mapCatching(done).onFailure {
                    if (!api.session.signedIn && history.isNotEmpty()) login()
                    note(it.message ?: getString(R.string.unable_to_connect))
                    if (body.childCount == 0) action(getString(R.string.retry)) { refresh() }
                }
            }
        }
    }
    fun mutate(path: String, method: String = "POST", data: JSONObject? = null, done: () -> Unit = ::refresh) {
        runTask({ api.call(path,method,data) }) { done() }
    }

    fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
    fun column(padding: Int = 0) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(padding),dp(padding),dp(padding),dp(padding))
    }
    fun note(message: String) = Snackbar.make(scroll,message,Snackbar.LENGTH_LONG).show()
    fun label(value: String, size: Int = 15, parent: LinearLayout = body) {
        if (value.isBlank()) return
        parent.addView(TextView(this).apply {
            text = value
            textSize = size.toFloat()
            setPadding(0,dp(6),0,dp(6))
            if (size >= 18) {
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
                ViewCompat.setAccessibilityHeading(this,true)
            }
        })
    }
    fun card(title: String, subtitle: String, open: (() -> Unit)? = null) {
        val content = column(16)
        label(title,18,content)
        label(subtitle,14,content)
        body.addView(MaterialCardView(this).apply {
            radius = dp(20).toFloat()
            addView(content)
            if (open != null) setOnClickListener { if (!busy) open() }
        }, LinearLayout.LayoutParams(-1,-2).apply { bottomMargin = dp(12) })
    }
    fun action(title: String, primary: Boolean = false, click: () -> Unit) {
        val style = if (primary) com.google.android.material.R.attr.materialButtonStyle else com.google.android.material.R.attr.materialButtonOutlinedStyle
        body.addView(MaterialButton(this,null,style).apply {
            text = title
            isAllCaps = false
            minHeight = dp(56)
            setOnClickListener { if (!busy) click() }
        })
    }

    fun field(name: String, initial: String = "", parent: LinearLayout = body, type: Int = InputType.TYPE_CLASS_TEXT): EditText {
        val layout = TextInputLayout(this).apply { hint = name }
        val edit = TextInputEditText(layout.context).apply {
            inputType = type
            setText(initial)
            if (name == getString(R.string.description) || name == getString(R.string.message)) {
                isSingleLine = false
                minLines = 3
            }
        }
        layout.addView(edit)
        if (type and InputType.TYPE_MASK_VARIATION == InputType.TYPE_TEXT_VARIATION_PASSWORD) layout.endIconMode = TextInputLayout.END_ICON_PASSWORD_TOGGLE
        parent.addView(layout,LinearLayout.LayoutParams(-1,-2).apply { bottomMargin = dp(14) })
        return edit
    }

    fun form(title: String, vararg fields: Pair<String,String>, submit: (List<String>) -> Unit) {
        val container = column(20)
        val edits = fields.map { field(it.first,it.second,container) }
        val dialog = MaterialAlertDialogBuilder(this).setTitle(title).setView(ScrollView(this).apply { addView(container) })
            .setNegativeButton(getString(R.string.cancel),null).setPositiveButton(getString(R.string.save),null).show()
        dialog.getButton(android.content.DialogInterface.BUTTON_POSITIVE).setOnClickListener {
            val values = edits.map { it.text.toString().trim() }
            if (values.first().isBlank()) edits.first().error = getString(R.string.required)
            else { dialog.dismiss(); submit(values) }
        }
    }
    fun confirm(title: String, message: String, accept: String, click: () -> Unit) {
        MaterialAlertDialogBuilder(this).setTitle(title).setMessage(message).setNegativeButton(getString(R.string.cancel),null)
            .setPositiveButton(accept) { _,_ -> click() }.show()
    }

    fun login(register: Boolean = false, address: String = api.session.server, userEmail: String = "") {
        history.clear()
        page("")
        body.setPadding(dp(22),dp(40),dp(22),dp(24))
        body.addView(ImageView(this).apply { setImageResource(R.drawable.logo) },dp(72),dp(72))
        label("BuildShare",34)
        label(if (register) getString(R.string.create_your_team_account) else getString(R.string.sign_in_to_your_build_server),18)
        val url = field(getString(R.string.server_url),address,type=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        action(getString(R.string.scan_server_qr_code)) {
            GmsBarcodeScanning.getClient(this).startScan().addOnSuccessListener(this) { code ->
                runCatching { serverAddress(code.rawValue.orEmpty(),BuildConfig.DEBUG) }
                    .onSuccess { url.setText(it) }.onFailure { note(getString(R.string.invalid_server_address)) }
            }.addOnFailureListener(this) { note(getString(R.string.scanner_unavailable)) }
        }
        val email = field(getString(R.string.email),userEmail,type=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS)
        val first = if (register) field(getString(R.string.first_name)) else null
        val last = if (register) field(getString(R.string.last_name)) else null
        val password = field(getString(R.string.password),type=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        action(if (register) getString(R.string.create_account) else getString(R.string.sign_in),true) {
            val server = url.text.toString()
            val user = email.text.toString()
            val pass = password.text.toString()
            val names = if (register) first?.text.toString() to last?.text.toString() else null
            if (user.isBlank() || pass.isEmpty()) note(getString(R.string.enter_your_email_and_password))
            else runTask({ api.login(server,user,pass,names) }) { rootPage(1) }
        }
        action(if (register) getString(R.string.already_registered_sign_in) else getString(R.string.create_account)) { login(!register, url.text.toString(), email.text.toString()) }
    }

    fun account() {
        page(getString(R.string.account))
        label(api.session.server)
        action(getString(R.string.sign_out)) { api.session.clear(); login() }
        runTask({ api.call("auth/me/") }) { card("${it.text("first_name")} ${it.text("last_name")}".trim().ifEmpty { getString(R.string.profile) },it.text("email")) }
    }
}
