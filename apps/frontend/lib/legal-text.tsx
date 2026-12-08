// ────────────────────────────────────────────────────────────────────────────
// Sheheri · the privacy notice, the community rules and the grievance page,
// in English and Hindi (DPDP Act 2023 section 5(3): English or a language of
// the Eighth Schedule; IT Rules 2021 rule 3(1)(a)).
//
// Every number and contact detail comes from GET /api/legal, so the pages say
// what the server is set to do. Change the words here, then raise
// PRIVACY_NOTICE_VERSION on the server: everyone is asked to accept again.
//
// This text was written for the code as it is; it is not legal advice. Have a
// lawyer read it before launch (see the report, section 14).
// ────────────────────────────────────────────────────────────────────────────
import Link from 'next/link';
import type { ReactNode } from 'react';
import type { GrievanceCategory, LegalDetails, NoticeLanguage } from './api';

export type LegalSection = { id: string; heading: string; body: ReactNode };
export type LegalDoc = { title: string; lead: string; sections: LegalSection[] };

const missingText = { en: 'not published yet', hi: 'अभी प्रकाशित नहीं' };

function period(days: number, lang: NoticeLanguage) {
  if (!days) return lang === 'en' ? 'with no fixed limit' : 'बिना तय सीमा के';
  if (days % 365 === 0) { const y = days / 365; return lang === 'en' ? `${y} year${y > 1 ? 's' : ''}` : `${y} साल`; }
  return lang === 'en' ? `${days} days` : `${days} दिन`;
}

function hours(n: number, lang: NoticeLanguage) {
  return lang === 'en' ? `${n} hour${n === 1 ? '' : 's'}` : `${n} घंटे`;
}

/** The operator's details, or a plain "not published yet". */
export function operatorLine(d: LegalDetails, lang: NoticeLanguage) {
  const name = d.operator.name ?? (lang === 'en' ? 'The operator of Sheheri (name not published yet)' : 'शहरी का संचालक (नाम अभी प्रकाशित नहीं)');
  return d.operator.address ? `${name}, ${d.operator.address}` : name;
}

export function OfficerCard({ d, lang }: { d: LegalDetails; lang: NoticeLanguage }) {
  const o = d.grievance_officer, none = missingText[lang];
  return <dl className="legal-officer">
    <div><dt>{lang === 'en' ? 'Grievance officer' : 'शिकायत अधिकारी'}</dt><dd>{o.name ?? none}</dd></div>
    <div><dt>{lang === 'en' ? 'Email' : 'ईमेल'}</dt><dd>{o.email ? <a href={`mailto:${o.email}`}>{o.email}</a> : none}</dd></div>
    {o.phone && <div><dt>{lang === 'en' ? 'Phone' : 'फ़ोन'}</dt><dd><a href={`tel:${o.phone.replace(/\s+/g, '')}`}>{o.phone}</a></dd></div>}
    <div><dt>{lang === 'en' ? 'Address' : 'पता'}</dt><dd>{operatorLine(d, lang)}</dd></div>
    {d.privacy_contact.email && d.privacy_contact.email !== o.email && <div><dt>{lang === 'en' ? 'Questions about your data' : 'आपके डेटा के बारे में सवाल'}</dt><dd><a href={`mailto:${d.privacy_contact.email}`}>{d.privacy_contact.email}</a></dd></div>}
  </dl>;
}

// ── privacy notice ──────────────────────────────────────────────────────────

export function privacyNotice(d: LegalDetails, lang: NoticeLanguage): LegalDoc {
  const r = d.retention, t = d.grievance_timelines, age = d.minimum_age;
  if (lang === 'hi') return {
    title: 'गोपनीयता सूचना',
    lead: `यह सूचना बताती है कि शहरी आपके बारे में क्या रखता है, क्यों, कितने समय तक, और आप इसके बारे में क्या कर सकते हैं। संस्करण ${d.notice_version}।`,
    sections: [
      { id: 'who', heading: 'शहरी कौन चलाता है', body: <p>{operatorLine(d, lang)}। अपने डेटा के बारे में सवाल: {d.privacy_contact.email ?? missingText.hi}, या <Link href="/grievance">शिकायत पेज</Link>।</p> },
      { id: 'what', heading: 'हम क्या रखते हैं', body: <ul>
        <li><b>आपका खाता:</b> एक बिना-नाम का उपनाम (आप इसे बदल सकते हैं), एक खाता नंबर, जुड़ने की तारीख, और आपने यह सूचना कब मानी: संस्करण, भाषा, और यह कि आपने बताया कि आपकी उम्र {age} साल या उससे ज़्यादा है।</li>
        <li><b>जो आप प्रोफ़ाइल में जोड़ें:</b> बायो और प्रोफ़ाइल फ़ोटो। अगर आप कोई बिज़नेस रजिस्टर करते हैं: उसका नाम, श्रेणी, फ़ोन नंबर और पता, जो उसके पेज पर दिखते हैं।</li>
        <li><b>जो आप यहाँ करते हैं:</b> पोस्ट, जवाब, फ़ोटो, पोल और पोल में वोट, पोस्ट पर वोट, सेव की हुई पोस्ट, आपके सुझाए हुए स्थान, आपकी रिपोर्ट, आपकी शिकायतें, और दूसरों को भेजे आपके मैसेज।</li>
        <li><b>जगह:</b> पोस्ट उस जगह पर दिखती है जो आप चुनें, या आपकी लोकेशन पर लगभग 250 मीटर तक गोल करके। आसपास की पोस्ट और जगहें दिखाने के लिए ऐप आपकी लोकेशन लगभग 100 मीटर तक गोल करके भेजता है; वह रखी नहीं जाती। आपकी सटीक GPS लोकेशन आपके फ़ोन से बाहर नहीं जाती। आप जो जगह जोड़ते हैं, वह वहीं सेव होती है जहाँ आप उसे नक्शे पर लगाते हैं।</li>
        <li><b>Google या GitHub जोड़ने पर:</b> सिर्फ़ वह खाता नंबर जो वह सेवा हमें देती है, ताकि अगली बार आपको पहचाना जा सके। आपका नाम या ईमेल नहीं। (शहरी के पुराने संस्करण उस सेवा का दिखने वाला नाम भी निजी तौर पर सेव करते थे: वह किसी को कभी नहीं दिखता, आपके डेटा डाउनलोड में है, और आप हमसे उसे मिटाने को कह सकते हैं।)</li>
        <li><b>इमरजेंसी अलर्ट, सिर्फ़ अगर आप उन्हें चालू करें:</b> जब तक वे चालू हैं तब तक आपकी लोकेशन, और SMS अलर्ट के लिए जोड़े गए फ़ोन नंबर का एक कोड-रूप (हैश)।</li>
        <li><b>तकनीकी:</b> एक साइन-इन कुकी (ज़रूरी; विज्ञापन या ट्रैकिंग कुकी नहीं), गलत इस्तेमाल रोकने के लिए आपका इंटरनेट (IP) पता, और सुरक्षा के लिए सर्वर लॉग।</li>
      </ul> },
      { id: 'seen', heading: 'दूसरे लोग क्या देखते हैं', body: <p>आपका उपनाम, प्रोफ़ाइल फ़ोटो, बायो, ऑरा और बैज, और आपकी पोस्ट व जवाब, जगह या मोटी दूरी के साथ। वे आपके खाते की जानकारी, साइन-इन या सटीक लोकेशन कभी नहीं देखते। मैसेज आप और वह व्यक्ति देखते हैं जिसे आपने लिखा; वे हमारे सर्वर पर रखे जाते हैं (एंड-टू-एंड एन्क्रिप्टेड नहीं)। मॉडरेटर वही देखते हैं जो उन्हें रिपोर्ट किया जाता है।</p> },
      { id: 'why', heading: 'हम इसका इस्तेमाल क्यों करते हैं', body: <><ul>
        <li>आपके लिए शहरी चलाने के लिए: आसपास की पोस्ट और जगहें, जवाब, वोट, सेव, मैसेज और नोटिफ़िकेशन;</li>
        <li>इसे सुरक्षित रखने के लिए: रिपोर्ट और मॉडरेशन, स्पैम और नकली खातों पर रोक, चेतावनी, सीमित दिखना और निलंबन;</li>
        <li>ऑरा और कम्युनिटी रैंकिंग निकालने के लिए;</li>
        <li>आपके अनुरोधों और शिकायतों का जवाब देने के लिए;</li>
        <li>भारतीय कानून मानने के लिए: कानून जो रिकॉर्ड माँगता है वे रखना, और अदालतों व सरकारी एजेंसियों के वैध आदेशों का जवाब देना।</li>
      </ul><p>इसके अलावा किसी और काम के लिए नहीं। हम इसे बेचते नहीं, और इसके आधार पर विज्ञापन नहीं दिखाते।</p></> },
      { id: 'others', heading: 'और कौन इसे संभालता है', body: <p>वे कंपनियाँ जो हमारे लिए शहरी के कुछ हिस्से चलाती हैं, सिर्फ़ वही काम करने के लिए: होस्टिंग और डेटाबेस, फ़ोटो स्टोरेज (Cloudinary), नक्शे की तस्वीरें (OpenFreeMap: नक्शा खुलने पर आपका ब्राउज़र उनसे जुड़ता है), साइन-इन (Google, GitHub, सिर्फ़ अगर आप इस्तेमाल करें), और इमरजेंसी अलर्ट के लिए एक SMS सेवा। “रास्ता” दबाने पर Google Maps खुलता है। पुलिस या दूसरे अधिकारियों को डेटा सिर्फ़ तब देते हैं जब भारतीय कानून ऐसा माँगे।</p> },
      { id: 'how-long', heading: 'हम इसे कितने समय तक रखते हैं', body: <ul>
        <li>आपका खाता और आपकी पोस्ट: जब तक आप उन्हें डिलीट न करें।</li>
        <li>खाता डिलीट करने के बाद: सब मिटा दिया जाता है, सिवाय आपकी साइन-इन जानकारी और रिपोर्ट हुई पोस्ट या जवाबों के एक सील रिकॉर्ड के, जो सिर्फ़ कानूनी माँग के लिए {period(r.deleted_account_hold_days, lang)} रखा जाता है, फिर मिटा दिया जाता है।</li>
        <li>आप जो पोस्ट या जवाब डिलीट करें, वह तुरंत हट जाता है; उसकी फ़ोटो स्टोरेज से भी मिटती है (अगर रिपोर्ट हुई थी, तो 180 दिन बाद)।</li>
        <li>24 घंटे वाली पोस्ट: समय पूरा होने पर छिप जाती है और {period(r.expired_post_keep_days, lang)} बाद मिटा दी जाती है।</li>
        <li>आपको कौन-सी पोस्ट दिखाई गईं (ताकि फ़ीड खुद को न दोहराए): {period(r.feed_history_days, lang)}। नोटिफ़िकेशन: {period(r.notification_days, lang)}। शिकायतें: बंद होने के {period(r.grievance_days, lang)} बाद तक। इमरजेंसी अलर्ट: {period(r.sos_event_days, lang)}।</li>
        <li>सुरक्षा के लिए सर्वर लॉग: लगभग एक साल।</li>
      </ul> },
      { id: 'rights', heading: 'आपके अधिकार', body: <ul>
        <li><b>देखना और डाउनलोड करना:</b> प्रोफ़ाइल → आपका डेटा → मेरा डेटा डाउनलोड करें।</li>
        <li><b>सुधारना:</b> प्रोफ़ाइल में अपना उपनाम और बायो बदलें; बाकी किसी चीज़ के लिए हमें लिखें।</li>
        <li><b>मिटाना:</b> प्रोफ़ाइल → खाता डिलीट करें, आपका खाता और आपकी पोस्ट मिटा देता है।</li>
        <li><b>सहमति वापस लेना:</b> देने जितना ही आसान: खाता डिलीट करने से सहमति वापस हो जाती है। शहरी को चलने के लिए ऊपर लिखा डेटा चाहिए, इसलिए सहमति वापस लेने का मतलब है खाता बंद करना।</li>
        <li><b>किसी को नामित करना</b> जो आपकी मृत्यु या असमर्थता की स्थिति में आपकी ओर से काम करे: <Link href="/grievance">शिकायत पेज</Link> पर बताएँ।</li>
        <li><b>शिकायत करना:</b> हमारे शिकायत अधिकारी से (नीचे); जवाब {period(t.resolve_days, lang)} के अंदर। संतुष्ट न हों तो आप भारत के डेटा संरक्षण बोर्ड (Data Protection Board of India) से शिकायत कर सकते हैं।</li>
        <li>निलंबित खाते के भी ये सब अधिकार रहते हैं: निलंबन वाली स्क्रीन पर इनके बटन हैं।</li>
      </ul> },
      { id: 'age', heading: 'उम्र', body: <p>शहरी सिर्फ़ {age} साल और उससे ज़्यादा उम्र के लोगों के लिए है। हम बच्चों का डेटा न माँगते हैं, न रखते हैं। अगर आपको किसी कम उम्र के व्यक्ति के खाते के बारे में पता है, तो <Link href="/grievance">शिकायत पेज</Link> पर बताएँ, हम उसे डिलीट कर देंगे।</p> },
      { id: 'changes', heading: 'बदलाव और याद दिलाना', body: <p>यह सूचना बदलने पर हम इसे फिर से दिखाते हैं और आगे बढ़ने से पहले आपसे इसे मानने को कहते हैं। हम सबको यह सूचना साल में एक बार, और कम्युनिटी के नियम हर तीन महीने में याद दिलाते हैं।</p> },
      { id: 'contact', heading: 'संपर्क', body: <OfficerCard d={d} lang={lang} /> },
    ],
  };
  return {
    title: 'Privacy notice',
    lead: `What Sheheri keeps about you, why, for how long, and what you can do about it. Version ${d.notice_version}.`,
    sections: [
      { id: 'who', heading: 'Who runs Sheheri', body: <p>{operatorLine(d, lang)}. Questions about your data: {d.privacy_contact.email ?? missingText.en}, or the <Link href="/grievance">grievance page</Link>.</p> },
      { id: 'what', heading: 'What we keep', body: <ul>
        <li><b>Your account:</b> a random alias (you can change it), an account number, the date you joined, and when you accepted this notice: the version, the language and that you said you are {age} or older.</li>
        <li><b>What you add to your profile:</b> a bio and a profile photo. If you register a business: its name, category, phone number and address, which are shown on its page.</li>
        <li><b>What you do here:</b> posts, replies, photos, polls and poll votes, votes on posts, saved posts, places you suggest, reports you send, complaints you file, and your messages to other people.</li>
        <li><b>Where:</b> a post is shown at the place you choose, or at your position rounded to about 250 m. To show posts and places near you, the app sends your position rounded to about 100 m; that is not stored. Your exact GPS position never leaves your phone. A place you add is saved where you pin it on the map.</li>
        <li><b>If you link Google or GitHub:</b> only the account number that service gives us, to recognise you next time. Not your name or email address. (Older versions of Sheheri also saved that service&apos;s display name, privately: it is never shown to anyone, it is in your data download, and you can ask us to erase it.)</li>
        <li><b>Emergency alerts, only if you turn them on:</b> your position while they are on, and a coded form (hash) of the phone number you link for SMS alerts.</li>
        <li><b>Technical:</b> one sign-in cookie (needed; no advertising or tracking cookies), your internet (IP) address to stop abuse, and server logs for security.</li>
      </ul> },
      { id: 'seen', heading: 'What other people see', body: <p>Your alias, profile photo, bio, Aura and badge, and your posts and replies with the place or a rough distance. They never see your account details, your sign-in or your exact position. Messages are seen by you and the person you write to; they are stored on our servers (not end-to-end encrypted). Moderators see what is reported to them.</p> },
      { id: 'why', heading: 'Why we use it', body: <><ul>
        <li>to run Sheheri for you: posts and places near you, replies, votes, saved posts, messages and notifications;</li>
        <li>to keep it safe: reports and moderation, limits against spam and fake accounts, warnings, limited visibility and suspensions;</li>
        <li>to work out Aura and the community rankings;</li>
        <li>to answer your requests and complaints;</li>
        <li>to meet Indian law: keeping the records it asks for, and answering lawful orders of courts and government agencies.</li>
      </ul><p>For nothing else. We do not sell it, and we do not show advertising based on it.</p></> },
      { id: 'others', heading: 'Who else handles it', body: <p>Companies that run parts of Sheheri for us, only to do that: hosting and the database, photo storage (Cloudinary), map pictures (OpenFreeMap: your browser connects to it when a map loads), sign-in (Google, GitHub, only if you use them) and, for emergency alerts, an SMS service. Tapping &ldquo;Directions&rdquo; opens Google Maps. We give data to the police or other authorities only when Indian law requires it.</p> },
      { id: 'how-long', heading: 'How long we keep it', body: <ul>
        <li>Your account and what you post: until you delete them.</li>
        <li>After you delete your account, everything is erased except a sealed record of your sign-in details and of any reported posts or replies, kept for {period(r.deleted_account_hold_days, lang)} for legal requests only, then erased.</li>
        <li>A post or reply you delete disappears at once; its photo is erased from storage too (if it was reported, after 180 days).</li>
        <li>24-hour posts are hidden when their time is up and erased {period(r.expired_post_keep_days, lang)} later.</li>
        <li>The list of posts you were shown (so the feed does not repeat itself): {period(r.feed_history_days, lang)}. Notifications: {period(r.notification_days, lang)}. Complaints: {period(r.grievance_days, lang)} after they are closed. Emergency alerts: {period(r.sos_event_days, lang)}.</li>
        <li>Server logs, for security: about one year.</li>
      </ul> },
      { id: 'rights', heading: 'Your rights', body: <ul>
        <li><b>See and download your data:</b> Profile → Your data → Download my data.</li>
        <li><b>Correct it:</b> change your alias and bio in your profile; for anything else, write to us.</li>
        <li><b>Erase it:</b> Profile → Delete account erases your account and what you posted.</li>
        <li><b>Withdraw your consent:</b> as easily as you gave it: deleting your account withdraws it. Sheheri needs the data above to work, so withdrawing consent means closing your account.</li>
        <li><b>Name someone to act for you</b> if you die or cannot act yourself: tell us on the <Link href="/grievance">grievance page</Link>.</li>
        <li><b>Complain:</b> to our grievance officer (below); you get an answer within {period(t.resolve_days, lang)}. If you are not satisfied, you can complain to the Data Protection Board of India.</li>
        <li>A suspended account keeps all of these rights: the suspended screen has the buttons.</li>
      </ul> },
      { id: 'age', heading: 'Age', body: <p>Sheheri is only for people aged {age} and older. We do not ask for or keep data about children. If you know of an account of someone younger, tell us on the <Link href="/grievance">grievance page</Link> and we will delete it.</p> },
      { id: 'changes', heading: 'Changes and reminders', body: <p>When this notice changes we show it again and ask you to accept it before you go on. We remind everyone of this notice once a year, and of the community rules every three months.</p> },
      { id: 'contact', heading: 'Contact', body: <OfficerCard d={d} lang={lang} /> },
    ],
  };
}

// ── community rules ─────────────────────────────────────────────────────────

export function communityRules(d: LegalDetails, lang: NoticeLanguage): LegalDoc {
  const t = d.grievance_timelines, age = d.minimum_age;
  if (lang === 'hi') return {
    title: 'कम्युनिटी के नियम और शर्तें',
    lead: `शहरी अपने इलाके की बातचीत के लिए है, एक उपनाम के साथ। इसका इस्तेमाल करके आप इन नियमों को मानते हैं। संस्करण ${d.notice_version}।`,
    sections: [
      { id: 'who', heading: 'शहरी कौन इस्तेमाल कर सकता है', body: <p>{age} साल और उससे ज़्यादा उम्र के लोग। एक व्यक्ति, एक खाता: नकली खाते नहीं, खुद को वोट देने के लिए बनाए खाते नहीं।</p> },
      { id: 'never', heading: 'ऐसा कुछ भी पोस्ट, अपलोड या मैसेज न करें जो', body: <ul>
        <li>किसी और का हो और जिसे शेयर करने का आपको हक़ न हो;</li>
        <li>अश्लील या पोर्नोग्राफ़िक हो, बच्चों का यौन चित्रण करे, या किसी की निजता में दख़ल दे, शरीर की निजता भी: जैसे बिना सहमति की निजी फ़ोटो;</li>
        <li>किसी का लिंग के आधार पर अपमान या उत्पीड़न करे, या किसी पर उसके धर्म, जाति, नस्ल या समुदाय के लिए हमला करे;</li>
        <li>मनी लॉन्ड्रिंग या जुए को बढ़ावा दे;</li>
        <li>बच्चों को नुकसान पहुँचाए;</li>
        <li>किसी पेटेंट, ट्रेडमार्क या कॉपीराइट का उल्लंघन करे;</li>
        <li>संदेश कहाँ से आया इस बारे में धोखा दे, या जानबूझकर साफ़ तौर पर झूठी या भ्रामक जानकारी फैलाए;</li>
        <li>किसी और व्यक्ति के होने का दिखावा करे;</li>
        <li>भारत की एकता, अखंडता, रक्षा, सुरक्षा या संप्रभुता, दूसरे देशों से मित्रतापूर्ण संबंधों या सार्वजनिक व्यवस्था के लिए ख़तरा हो, किसी अपराध के लिए उकसाए, या किसी जाँच में रुकावट डाले;</li>
        <li>कोई वायरस या नुकसान पहुँचाने वाला कोड रखे;</li>
        <li>झूठा हो और धोखा देने, किसी को नुकसान पहुँचाने या गुमराह करके पैसा कमाने के लिए हो;</li>
        <li>किसी भी भारतीय कानून को तोड़े।</li>
      </ul> },
      { id: 'also', heading: 'शहरी पर यह भी नहीं', body: <p>दूसरों के फ़ोन नंबर, पते या फ़ोटो उनकी सहमति के बिना शेयर न करें। धमकी, पीछा करना या तंग करना नहीं। स्पैम, वोट के गुट, या खाते खरीदना-बेचना नहीं। बिज़नेस के ऑफ़र सच्चे और ईमानदार हों।</p> },
      { id: 'consequences', heading: 'नियम तोड़ने पर क्या होता है', body: <ul>
        <li>हम आपकी पोस्ट हटा सकते हैं, और शहरी का आपका इस्तेमाल सीमित या बंद कर सकते हैं: पहले चेतावनी, फिर सीमित दिखना, फिर निलंबन। गंभीर मामलों में (जैसे निजी फ़ोटो या धमकी) सीधा निलंबन हो सकता है।</li>
        <li>कानून तोड़ने पर आप भारतीय कानूनों के तहत ज़िम्मेदार हो सकते हैं, जैसे भारतीय न्याय संहिता 2023, सूचना प्रौद्योगिकी अधिनियम 2000 और पॉक्सो अधिनियम 2012। जहाँ कानून माँगे, हम अधिकारियों को सूचना देते हैं और उन्हें खाते की जानकारी देते हैं।</li>
        <li>किसी फ़ैसले के ख़िलाफ़ आप <Link href="/grievance">शिकायत पेज</Link> पर अपील कर सकते हैं।</li>
      </ul> },
      { id: 'content', heading: 'आपकी पोस्ट', body: <p>आप जो पोस्ट करते हैं वह आपकी ही रहती है। जब तक आप उसे यहाँ रखते हैं, आप शहरी को उसे रखने और ऐप में लोगों को दिखाने की अनुमति देते हैं। आप उसे कभी भी डिलीट कर सकते हैं।</p> },
      { id: 'reports', heading: 'रिपोर्ट और शिकायतें', body: <p>कोई भी पोस्ट, जवाब या खाते को रिपोर्ट कर सकता है; मॉडरेटर फ़ैसला करते हैं। निजी फ़ोटो या किसी और बनकर पेश होने की शिकायत पर {hours(t.urgent_hours, lang)} के अंदर, बाकी हटाने की माँग पर {hours(t.removal_hours, lang)} के अंदर कार्रवाई होती है, और बाकी सबका जवाब {period(t.resolve_days, lang)} के अंदर: <Link href="/grievance">शिकायत पेज</Link> देखें।</p> },
      { id: 'aura', heading: 'ऑरा, रैंकिंग और ऑफ़र', body: <p>ऑरा और रैंकिंग कम्युनिटी के संकेत हैं, पहचान या किसी पोस्ट के सच होने का सबूत नहीं। बिज़नेस के ऑफ़र उन्हीं की तरफ़ से हैं; भरोसा करने से पहले जाँच लें।</p> },
      { id: 'emergency', heading: 'इमरजेंसी', body: <p>शहरी कोई इमरजेंसी सेवा नहीं है। इमरजेंसी में 112 पर कॉल करें।</p> },
      { id: 'changes', heading: 'बदलाव', body: <p>हम ये नियम बदल सकते हैं; नया संस्करण आपको दिखाया जाएगा। हम सबको ये नियम हर तीन महीने में याद दिलाते हैं। ये शर्तें भारत के कानूनों के अधीन हैं।</p> },
    ],
  };
  return {
    title: 'Community rules and terms',
    lead: `Sheheri is for conversations about your area, under an alias. By using it you agree to these rules. Version ${d.notice_version}.`,
    sections: [
      { id: 'who', heading: 'Who can use Sheheri', body: <p>People aged {age} and older. One person, one account: no fake accounts, no accounts made to vote for yourself.</p> },
      { id: 'never', heading: 'Do not post, upload or send anything that', body: <ul>
        <li>belongs to someone else and you have no right to share;</li>
        <li>is obscene or pornographic, sexualises children, or invades someone&apos;s privacy, including bodily privacy: for example intimate photos shared without consent;</li>
        <li>insults or harasses anyone because of their gender, or attacks anyone for their religion, caste, race or community;</li>
        <li>promotes money laundering or gambling;</li>
        <li>harms children;</li>
        <li>infringes a patent, trademark or copyright;</li>
        <li>misleads people about where a message came from, or knowingly spreads information that is clearly false or misleading;</li>
        <li>pretends to be another person;</li>
        <li>threatens the unity, integrity, defence, security or sovereignty of India, its friendly relations with other countries or public order, incites a crime, or obstructs an investigation;</li>
        <li>contains a virus or other harmful code;</li>
        <li>is false and meant to cheat, to harm anyone, or to make money by misleading people;</li>
        <li>breaks any Indian law.</li>
      </ul> },
      { id: 'also', heading: 'Also not on Sheheri', body: <p>Sharing other people&apos;s phone numbers, addresses or photos without their consent. Threats, stalking or bullying. Spam, vote rings, buying or selling accounts. Business offers must be real and honest.</p> },
      { id: 'consequences', heading: 'What happens if you break the rules', body: <ul>
        <li>We can remove what you posted and limit or end your use of Sheheri: first a warning, then limited visibility, then suspension. Serious cases (for example intimate images or threats) can lead straight to suspension.</li>
        <li>Breaking the law can make you liable under Indian laws such as the Bharatiya Nyaya Sanhita 2023, the Information Technology Act 2000 and the POCSO Act 2012. Where the law requires it, we report to the authorities and give them the account&apos;s details.</li>
        <li>You can appeal a decision on the <Link href="/grievance">grievance page</Link>.</li>
      </ul> },
      { id: 'content', heading: 'Your posts', body: <p>What you post stays yours. As long as you keep it here, you allow Sheheri to store it and show it to people in the app. You can delete it at any time.</p> },
      { id: 'reports', heading: 'Reports and complaints', body: <p>Anyone can report a post, reply or account; moderators decide. Complaints about intimate images or impersonation are acted on within {hours(t.urgent_hours, lang)}, other requests to remove content within {hours(t.removal_hours, lang)}, and everything else is answered within {period(t.resolve_days, lang)}: see the <Link href="/grievance">grievance page</Link>.</p> },
      { id: 'aura', heading: 'Aura, rankings and offers', body: <p>Aura and rankings are community signals, not proof of identity or that a post is true. Offers from businesses come from those businesses; check before you rely on them.</p> },
      { id: 'emergency', heading: 'Emergencies', body: <p>Sheheri is not an emergency service. In an emergency, call 112.</p> },
      { id: 'changes', heading: 'Changes', body: <p>We may change these rules; you will be shown the new version. We remind everyone of them every three months. These terms are governed by the laws of India.</p> },
    ],
  };
}

// ── the short version, on the consent screen ───────────────────────────────

export function consentSummary(d: LegalDetails, lang: NoticeLanguage): string[] {
  const t = d.grievance_timelines;
  if (lang === 'hi') return [
    'हम आपका उपनाम, आपकी पोस्ट, जवाब, वोट और मैसेज, और यह सहमति रखते हैं।',
    'आपकी पोस्ट आपके इलाके में आपके उपनाम के साथ सबको दिखती हैं, उस जगह पर जो आप चुनें या लगभग 250 मीटर तक गोल की गई लोकेशन पर। आपकी सटीक लोकेशन आपके फ़ोन से बाहर नहीं जाती।',
    'मैसेज हमारे सर्वर पर रखे जाते हैं और एंड-टू-एंड एन्क्रिप्टेड नहीं हैं।',
    'हम यह सब ऐप चलाने, इसे सुरक्षित रखने (मॉडरेशन, स्पैम पर रोक) और भारतीय कानून मानने के लिए इस्तेमाल करते हैं। हम आपका डेटा बेचते नहीं।',
    'आप कभी भी अपना डेटा डाउनलोड कर सकते हैं या खाता डिलीट कर सकते हैं (प्रोफ़ाइल → आपका डेटा)। डिलीट करने से यह सहमति वापस हो जाती है।',
    `शिकायत: हमारे शिकायत अधिकारी ${period(t.resolve_days, lang)} के अंदर जवाब देते हैं; निजी फ़ोटो या किसी और बनकर पेश होने पर ${hours(t.urgent_hours, lang)} के अंदर।`,
  ];
  return [
    'We keep your alias, your posts, replies, votes and messages, and this consent.',
    'Your posts are public in your area under your alias, at the place you pick or your position rounded to about 250 m. Your exact position never leaves your phone.',
    'Messages are stored on our servers and are not end-to-end encrypted.',
    'We use all this to run the app, keep it safe (moderation, anti-spam) and follow Indian law. We do not sell your data.',
    'You can download your data or delete your account at any time (Profile → Your data). Deleting withdraws this consent.',
    `Complaints: our grievance officer answers within ${period(t.resolve_days, lang)}; intimate images or impersonation within ${hours(t.urgent_hours, lang)}.`,
  ];
}

// ── grievances ─────────────────────────────────────────────────────────────

export const GRIEVANCE_CHOICES: Record<NoticeLanguage, Array<{ value: GrievanceCategory; label: string; hint: string }>> = {
  en: [
    { value: 'intimate_image', label: 'An intimate or nude image of me', hint: 'A photo or video of you nude, in a sexual act or made to look like that (morphed), shared without your consent.' },
    { value: 'impersonation', label: 'Someone is pretending to be me', hint: 'An account or post that uses your name, photo or identity.' },
    { value: 'content', label: 'Content that should be removed', hint: 'Something that breaks the law or the rules: threats, hate, your personal details, copyright…' },
    { value: 'account', label: 'My account or a suspension (appeal)', hint: 'You think a moderation decision about you was wrong.' },
    { value: 'privacy', label: 'My personal data', hint: 'See, correct or erase your data, withdraw consent, or name someone to act for you.' },
    { value: 'other', label: 'Something else', hint: 'Any other problem with Sheheri.' },
  ],
  hi: [
    { value: 'intimate_image', label: 'मेरी निजी या नग्न फ़ोटो', hint: 'आपकी नग्न, यौन या वैसी दिखने के लिए बदली गई (मॉर्फ़्ड) फ़ोटो या वीडियो, जो आपकी सहमति के बिना शेयर की गई।' },
    { value: 'impersonation', label: 'कोई मेरे होने का दिखावा कर रहा है', hint: 'कोई खाता या पोस्ट जो आपका नाम, फ़ोटो या पहचान इस्तेमाल करे।' },
    { value: 'content', label: 'ऐसी पोस्ट जो हटनी चाहिए', hint: 'कुछ ऐसा जो कानून या नियम तोड़े: धमकी, नफ़रत, आपकी निजी जानकारी, कॉपीराइट…' },
    { value: 'account', label: 'मेरा खाता या निलंबन (अपील)', hint: 'आपको लगता है कि आपके बारे में मॉडरेशन का फ़ैसला ग़लत था।' },
    { value: 'privacy', label: 'मेरा निजी डेटा', hint: 'अपना डेटा देखें, सुधारें या मिटाएँ, सहमति वापस लें, या किसी को अपनी ओर से नामित करें।' },
    { value: 'other', label: 'कुछ और', hint: 'शहरी से जुड़ी कोई और समस्या।' },
  ],
};

export function grievanceTimeline(d: LegalDetails, lang: NoticeLanguage): string[] {
  const t = d.grievance_timelines;
  if (lang === 'hi') return [
    'हर शिकायत को तुरंत एक टिकट नंबर मिलता है।',
    `निजी या नग्न फ़ोटो, और किसी और बनकर पेश होना: ${hours(t.urgent_hours, lang)} के अंदर कार्रवाई।`,
    `पोस्ट हटाने की बाकी माँगें: ${hours(t.removal_hours, lang)} के अंदर।`,
    `बाकी सब: ${period(t.resolve_days, lang)} के अंदर जवाब।`,
  ];
  return [
    'Every complaint gets a ticket number at once.',
    `Intimate or nude images, and impersonation: acted on within ${hours(t.urgent_hours, lang)}.`,
    `Other requests to remove content: within ${hours(t.removal_hours, lang)}.`,
    `Everything else: answered within ${period(t.resolve_days, lang)}.`,
  ];
}

export function grievanceAfter(lang: NoticeLanguage): ReactNode {
  if (lang === 'hi') return <>
    <p><b>जवाब से संतुष्ट नहीं?</b> हमारे जवाब के 30 दिन के अंदर आप शिकायत अपीलीय समिति (Grievance Appellate Committee) से अपील कर सकते हैं: <a href="https://gac.gov.in" target="_blank" rel="noreferrer">gac.gov.in</a>। अपने निजी डेटा की शिकायत के लिए आप भारत के डेटा संरक्षण बोर्ड से भी संपर्क कर सकते हैं।</p>
    <p><b>ख़तरा या अपराध?</b> अगर किसी की जान ख़तरे में है, तो 112 पर कॉल करें। साइबर अपराध की रिपोर्ट के लिए 1930 पर कॉल करें या <a href="https://cybercrime.gov.in" target="_blank" rel="noreferrer">cybercrime.gov.in</a> पर जाएँ।</p>
  </>;
  return <>
    <p><b>Not satisfied with the answer?</b> Within 30 days of our answer you can appeal to the Grievance Appellate Committee: <a href="https://gac.gov.in" target="_blank" rel="noreferrer">gac.gov.in</a>. For complaints about your personal data you can also go to the Data Protection Board of India.</p>
    <p><b>Danger or a crime?</b> If someone is in danger, call 112. To report a cybercrime, call 1930 or go to <a href="https://cybercrime.gov.in" target="_blank" rel="noreferrer">cybercrime.gov.in</a>.</p>
  </>;
}
