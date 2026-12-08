// ────────────────────────────────────────────────────────────────────────────
// Sheheri · language strings
//
// Two modes, both branded to feel like Sheheri:
//   • "desi"   — light, conversational Hinglish
//   • "street" — clear English. Navigation and actions stay literal.
//
// Use via the useLanguage() hook → t('nav.feed')
// ────────────────────────────────────────────────────────────────────────────

export type LangMode = 'desi' | 'street';

export const LANG_MODES: LangMode[] = ['desi', 'street'];

// Full string table. When adding keys, add both `desi` and `street` variants.
export const STRINGS: Record<string, Record<LangMode, string>> = {
  // ── nav ─────────────────────────────────────────────────────────────
  'nav.feed': { desi: "Home", street: "Home" },
  'nav.explore': { desi: "Explore", street: "Explore" },
  'nav.notifications': { desi: "Notifications", street: "Notifications" },
  'nav.messages': { desi: "Inbox", street: "Inbox" },
  'nav.bookmarks': { desi: "Saved", street: "Saved" },
  'nav.profile': { desi: "Profile", street: "Profile" },
  'nav.rankings': { desi: "Community rankings", street: "Community rankings" },
  'nav.stats':         { desi: 'Stats',           street: 'Stats' },
  'nav.offRecord': { desi: "Messages", street: "Messages" },

  // ── actions ─────────────────────────────────────────────────────────
  'action.newPost': { desi: "New post", street: "New post" },
  'action.publish': { desi: "Post", street: "Post" },
  'action.draft': { desi: "Drafts", street: "Drafts" },
  'action.edit': { desi: "Edit", street: "Edit" },
  'action.delete': { desi: "Delete", street: "Delete" },
  'action.report': { desi: "Report", street: "Report" },
  'action.reportAuthor': { desi: "Report author", street: "Report author" },
  'action.block': { desi: "Block", street: "Block" },
  'action.upvote': { desi: "Tathya", street: "Fax" },
  'action.downvote': { desi: "Afwah", street: "Cap" },
  'action.response': { desi: "Tumhara take", street: "Your response" },
  'action.responseScore': { desi: "Net responses", street: "Net responses" },
  'action.bookmark': { desi: "Save", street: "Save" },
  'action.reply': { desi: "Reply", street: "Reply" },
  'action.navigate': { desi: "Directions", street: "Directions" },
  'action.share': { desi: "Share", street: "Share" },
  'action.mapToggle': { desi: "View map", street: "View map" },
  'action.dropHere': { desi: "Post here", street: "Post here" },
  'action.more': { desi: "More", street: "More" },

  // ── sort ────────────────────────────────────────────────────────────
  'sort.trending': { desi: "Trending", street: "Trending" },
  'sort.fresh': { desi: "Latest", street: "Latest" },
  'sort.top': { desi: "Top", street: "Top" },
  'sort.controversial': { desi: "Mixed opinions", street: "Mixed opinions" },

  // ── filters ─────────────────────────────────────────────────────────
  'filter.allPlaces':     { desi: 'Poora sheher',  street: 'Full city' },
  'filter.allCategories': { desi: 'Sab',           street: 'Everything' },

  // ── post meta ───────────────────────────────────────────────────────
  'post.comments': { desi: "Replies", street: "Replies" },
  'post.votes': { desi: "Votes", street: "Votes" },
  'post.saves': { desi: "Saves", street: "Saves" },
  'post.verified': { desi: "Location checked", street: "Location checked" },
  'post.ephemeral': { desi: "24-hour post", street: "24-hour post" },
  'post.poll': { desi: "Poll", street: "Poll" },

  // ── composer ────────────────────────────────────────────────────────
  'composer.title': { desi: "Title", street: "Title" },
  'composer.place': { desi: "Place", street: "Place" },
  'composer.content': { desi: "Your post", street: "Your post" },
  'composer.tags': { desi: "Tags", street: "Tags" },
  'composer.addPhoto':  { desi: 'Photo daalo',         street: 'Add a shot' },
  'composer.pollQ': { desi: "Ask a question", street: "Ask a question" },
  'composer.words': { desi: "Words", street: "Words" },
  'composer.tagsCount': { desi: "Tags added", street: "Tags added" },

  // ── identity ────────────────────────────────────────────────────────
  'identity.nameLabel': { desi: "Alias", street: "Alias" },
  'identity.namePrompt': { desi: "Yahan kaunsa alias use karoge?", street: "Choose your alias here" },
  'identity.nameHelp': { desi: "Public alias hai. Real name zaroori nahi.", street: "Your public alias. No real name needed." },
  'identity.aura': { desi: "Aura", street: "Aura" },
  'identity.bio': { desi: "Bio", street: "Bio" },
  'identity.edit': { desi: "Edit profile", street: "Edit profile" },

  // ── messages ────────────────────────────────────────────────────────
  'messages.send': { desi: "Send", street: "Send" },
  'messages.input': { desi: "Message likho…", street: "Type a message…" },
  'messages.empty': { desi: "Abhi koi chat nahi.", street: "No conversations yet." },

  // ── search ──────────────────────────────────────────────────────────
  'search.placeholder': { desi: "Posts aur places search karo", street: "Search posts and places" },

  // ── auth ────────────────────────────────────────────────────────────
  'auth.login': { desi: "Sign in", street: "Sign in" },
  'auth.logout': { desi: "Sign out", street: "Sign out" },
  'auth.loginWith': { desi: "Continue with Google", street: "Continue with Google" },
  'auth.loginPrompt': { desi: "Sign in to continue", street: "Sign in to continue" },
  'auth.loginReason':{ desi: 'Sheheri hamesha anonymous use kar sakte ho. Login sirf account sessions aur devices mein continue karne ke liye hai.', street: 'You can use Sheheri anonymously forever. Login is only for account continuity across sessions.' },

  // ── state ───────────────────────────────────────────────────────────
  'state.loading': { desi: "Loading…", street: "Loading…" },
  'state.error': { desi: "Load nahi hua. Try again.", street: "Could not load. Try again." },
  'state.emptyFeed': { desi: "Abhi koi post nahi.", street: "No posts yet." },
  'state.notFound': { desi: "Post nahi mila.", street: "Post not found." },

  // ── sidebar ─────────────────────────────────────────────────────────
  'sidebar.spotlight': { desi: 'Is hafte ki awaaz',  street: 'Loudest voice' },
  'sidebar.places':    { desi: 'Zinda mohalle',      street: 'Active spots' },
  'sidebar.tags':      { desi: 'Abhi kya chal raha hai', street: "What's in the air" },
  'sidebar.writeCTA':  { desi: 'Kuch asli likh',     street: 'Drop something real' },

  // ── time-of-day badges ──────────────────────────────────────────────
  'time.lateNight': { desi: 'Raat ko',        street: 'Late night' },
  'time.morning':   { desi: 'Subah',          street: 'Morning' },
  'time.midday':    { desi: 'Dopahar',        street: 'Midday' },
  'time.afternoon': { desi: 'Sham se pehle',  street: 'Afternoon' },
  'time.evening':   { desi: 'Sham',           street: 'Evening' },
  'time.night':     { desi: 'Raat',           street: 'Night' },

  // ── map-specific ────────────────────────────────────────────────────
  'map.missingKey': {
    desi: 'NEXT_PUBLIC_GOOGLE_MAPS_API_KEY .env.local mein daalo',
    street: 'Add NEXT_PUBLIC_GOOGLE_MAPS_API_KEY to your .env.local',
  },

  // ── street-score (place activity) ───────────────────────────────────
  'score.quiet':  { desi: 'Sannata',           street: 'Dead quiet' },
  'score.low':    { desi: 'Thoda chal raha',   street: 'A little alive' },
  'score.active': { desi: 'Garam hai',         street: 'Active' },
  'score.hot':    { desi: 'Bahut garam',       street: 'Popping' },

  // ── public profile ──────────────────────────────────────────────────
  'profile.messageCTA':   { desi: 'Message karo',     street: 'Message them' },
  'profile.notFound': { desi: "Profile nahi mila.", street: "Profile not found." },
  'profile.banned': { desi: "Account unavailable", street: "Account unavailable" },
  'profile.joinedOn': { desi: "Joined", street: "Joined" },
  'profile.publicPosts': { desi: "Posts", street: "Posts" },
  'profile.aura': { desi: "Aura", street: "Aura" },

  // ── rankings page ───────────────────────────────────────────────────
  'rankings.title': { desi: "Community rankings", street: "Community rankings" },
  'rankings.subtitle': { desi: "Community contributions, ek jagah.", street: "Community contributions, in one place." },
  'rankings.posts': { desi: "Posts", street: "Posts" },
  'rankings.empty':       { desi: 'Abhi list khaali hai.', street: 'Rankings are empty.' },

  // ── explore / scout ─────────────────────────────────────────────────
  'explore.title': { desi: "Explore nearby", street: "Explore nearby" },
  'explore.drawer.close': { desi: 'Band karo',         street: 'Close' },
  'explore.drawer.seeAll': { desi: "See all posts", street: "See all posts" },
  'explore.drawer.lastPosts': { desi: "Latest posts", street: "Latest posts" },
  'explore.drawer.empty': { desi: "No posts here yet", street: "No posts here yet" },

  // ── comments ────────────────────────────────────────────────────────
  'comment.react':         { desi: 'React',              street: 'React' },
  'comment.reply': { desi: "Reply", street: "Reply" },
  'comment.report':        { desi: 'Report',             street: 'Report' },
  'comment.replyingTo': { desi: "Replying to", street: "Replying to" },
  'comment.viewMedia':     { desi: 'Photo dekho',        street: 'view attached media' },
  'comment.emptyTitle': { desi: "No replies yet", street: "No replies yet" },
  'comment.emptyBody': { desi: "Koi take hai? Reply karo.", street: "Got a take? Add a reply." },
  'comment.auraSuffix': { desi: "Aura", street: "Aura" },

  // ── poll-card ───────────────────────────────────────────────────────
  'poll.voteSingular':   { desi: 'raay',           street: 'vote' },
  'poll.votePlural':     { desi: 'raayen',         street: 'votes' },
  'poll.closed':         { desi: 'Band ho gaya',   street: 'Closed' },
  'poll.closesPrefix':   { desi: 'Band hoga',      street: 'Closes' },

  // ── post-card (extras) ──────────────────────────────────────────────
  'post.expiresPrefix':  { desi: 'Khatam hoga',    street: 'Expires' },

  // ── post detail page ────────────────────────────────────────────────
  'postDetail.title': { desi: "Post", street: "Post" },
  'postDetail.subtitle': { desi: "Post aur replies.", street: "The post and its replies." },
  'postDetail.related': { desi: "Related posts", street: "Related posts" },
  'postDetail.composerKicker': { desi: "Reply", street: "Reply" },
  'postDetail.composerHeading': { desi: "Add your take", street: "Add your take" },
  'postDetail.clearReplyTarget':  { desi: 'Reply hatao',                    street: 'Clear reply target' },
  'postDetail.replyPlaceholder': { desi: "Koi take, sawaal ya useful detail?", street: "Add a take, question or useful detail…" },
  'postDetail.mediaPlaceholder':  { desi: 'Photo URL (optional)',           street: 'Optional media URL' },
  'postDetail.postReply': { desi: "Reply", street: "Reply" },
  'postDetail.postingReply': { desi: "Posting…", street: "Posting…" },
  'postDetail.moreFromPrefix':    { desi: 'Aur suno',                       street: 'More from' },
  'postDetail.threadKicker': { desi: "Replies", street: "Replies" },
  'postDetail.repliesSuffix':     { desi: 'jawab',                          street: 'replies' },
  'postDetail.replyTooShort':     { desi: 'Zara lamba jawab likho.',        street: 'Write a fuller reply first.' },
  'postDetail.reportPrompt':      { desi: 'Moderators ko kya bataun?',      street: 'What should moderators know?' },
  'postDetail.reportSubmitted':   { desi: 'Report pahunch gayi.',           street: 'Report submitted.' },
  'postDetail.blockConfirm':      {
    desi: 'Is awaaz ko chup karun aur feed pe wapas jaun? Iske qisse aur jawab chhup jaayenge.',
    street: 'Block this author and return to the feed? Their stories and replies will be hidden.',
  },
  'postDetail.replyFailed':       { desi: 'Jawab nahi gaya.',               street: 'Reply failed.' },
  'postDetail.loadFailed':        { desi: 'Qissa khul nahi raha.',          street: 'Unable to load post.' },

  // ── composer (extras) ───────────────────────────────────────────────
  'composer.heroTitle':           {
    desi: 'Aisa qissa likho jo galli ka lage',
    street: 'Draft a story that feels like it belongs to the street',
  },
  'composer.heroSubtitle':        {
    desi: 'Polls, pal bhar ke qisse, aur location verify — sab ab hai.',
    street: 'Polls, ephemeral stories, and location verification are now available.',
  },
  'composer.panelKicker':         { desi: 'Likhne ki jagah',                street: 'Composer' },
  'composer.panelHeading':        { desi: 'Kahani tay karo',                street: 'Shape the story' },
  'composer.sidebarTitle':        {
    desi: 'Sheheri pe achha qissa kaisa hota hai',
    street: 'What makes a Sheheri post work',
  },
  'composer.sidebarCopy':         {
    desi: 'Jagah pehle, phir wahan ka mood, patterns, ya aadten jo naksha nahi dikhata.',
    street: 'Lead with the place, then describe the behavior, mood, or pattern that regular maps miss.',
  },
  'composer.previewKicker':       { desi: 'Live jhalak',                    street: 'Live preview' },
  'composer.previewHeading':      { desi: 'Sheher aise dekhega',            street: 'How the city will see it' },
  'composer.titlePlaceholder':    { desi: 'Is jagah ka sach kya hai?',      street: 'What is the truth about this place?' },
  'composer.placePlaceholder':    { desi: 'CP, Khan Market, Indiranagar...', street: 'Connaught Place, Khan Market, Indiranagar...' },
  'composer.contentPlaceholder':  {
    desi: 'Wahan ki asli hawa, pattern, log, aur kyun ye jagah yaad reh jaati hai — sab likho.',
    street: 'Describe the real atmosphere, the pattern, the people, and why this place stays in your head.',
  },
  'composer.tagsPlaceholder':     { desi: 'after-hours, soft-launch, student-zone', street: 'after-hours, soft-launch, student-zone' },
  'composer.pollQPlaceholder':    { desi: 'Is gali ki sabse achhi chai kahan?', street: 'Best chai stall on this street?' },
  'composer.pollOptionsLabel':    { desi: 'Poll ke options (comma se, 2–8)', street: 'Poll options (comma-separated, 2–8)' },
  'composer.pollOptionsPlaceholder': { desi: 'Option A, Option B, Option C', street: 'Option A, Option B, Option C' },
  'composer.pollOptionalSuffix':  { desi: '(marzi ki baat)',                street: '(optional)' },
  'composer.verifyLocation':      { desi: 'Jagah verify karo',              street: 'Verify location' },
  'composer.selectedPrefix':      { desi: 'Chuni hui',                      street: 'Selected' },
  'composer.removeImage':         { desi: 'Photo hatao',                    street: 'Remove image' },
  'composer.uploadPreview':       { desi: 'Upload ki jhalak',               street: 'Upload preview' },
  'composer.uploading':           { desi: 'Upload ho raha...',              street: 'Uploading...' },
  'composer.uploadingImage':      { desi: 'Photo upload ho rahi...',        street: 'Uploading image...' },
  'composer.publishing':          { desi: 'Daal raha...',                   street: 'Publishing...' },
  'composer.errorTitleShort':     { desi: 'Headline kam se kam 6 akshar ka ho.', street: 'Title must be at least 6 characters.' },
  'composer.errorContentShort':   { desi: 'Kahani kam se kam 16 akshar ki ho.', street: 'Story must be at least 16 characters.' },
  'composer.errorPlaceShort':     { desi: 'Sahi jagah chuno.',              street: 'Pick an exact place.' },
  'composer.errorPollNeedsOptions': {
    desi: 'Poll ke liye kam se kam 2 options chahiye. Options daalo ya question hatao.',
    street: 'A poll needs at least 2 options. Add more or remove the question.',
  },
  'composer.errorPublishFailed':  { desi: 'Daal nahi paaye.',               street: 'Unable to publish.' },
  'composer.errorUploadFail':     { desi: 'Upload fail. 8MB se chota rakho.', street: 'Upload failed. Keep it under 8MB.' },
  'composer.errorGeoUnsupported': { desi: 'Tumhara browser geolocation support nahi karta.', street: 'Geolocation is not supported by your browser.' },
  'composer.statusLocCaptured':   { desi: 'Location le li. Qissa verified milega.', street: 'Location captured. Your post will be marked as verified.' },
  'composer.statusLocDenied':     { desi: 'Location nahi mili. Qissa unverified rahega.', street: 'Location access denied. Post will be unverified.' },
  'composer.previewTitle':        {
    desi: 'Ek headline jo lage koi local sach bol raha hai',
    street: 'A headline that sounds like a local finally telling the truth',
  },
  'composer.previewContent':      {
    desi: 'Yahan likho mood, log, waqt, aur jagah ka asli ehsaas — jab koi nakli nahi banta.',
    street: 'Use this space to describe the mood, the people, the timing, and what the place really feels like when nobody is pretending.',
  },
  'composer.previewPlace':        { desi: 'Sahi jagah chuno',           street: 'Pick the exact place' },
  'composer.previewAuthorName':   { desi: 'galli ki awaaz',             street: 'Street voice' },
  'composer.previewAuthorBio':    { desi: 'Preview mode',               street: 'Preview mode' },
  'composer.previewAuraBadge':    { desi: 'Dekhne wala',                street: 'Observer' },

  // ── home / feed extras ──────────────────────────────────────────────
  'home.statStories':     { desi: 'Qisse',            street: 'Stories' },
  'home.statPlaces':      { desi: 'Jagah',            street: 'Places' },
  'home.statTopMood':     { desi: 'Top mood',         street: 'Top mood' },
  'home.spotlightFallback': {
    desi: 'Ye awaaz sheher mein goonj rahi hai.',
    street: 'This voice is resonating with the city.',
  },
  'home.spotlightSubtle': {
    desi: 'Sabse tez local awaaz yahan dikhegi.',
    street: 'The strongest local voice shows up here.',
  },
  'home.emptyBody':       {
    desi: 'Koi aur jagah try karo, ya search halka karo.',
    street: 'Try a different place, a softer search term, or open the feed back up.',
  },
  'home.ctaCopy':         {
    desi: 'Achhe Sheheri qisse specific hote hain, jagah se jude, aur mood ke baare mein honest.',
    street: 'Great Sheheri stories are specific, place-rooted, and honest about the mood of a place.',
  },
  'home.errorVote':       { desi: 'Vote nahi laga.',     street: 'Vote failed.' },
  'home.errorSave':       { desi: 'Pin nahi laga.',      street: 'Save failed.' },
  'home.errorReport':     { desi: 'Report nahi gayi.',   street: 'Report failed.' },
  'home.errorBlock':      { desi: 'Chup nahi kar paaye.', street: 'Block failed.' },
  'home.reportPrompt':    {
    desi: 'Sheheri ko batao kya garbar lag raha hai.',
    street: 'Tell Sheheri what feels off about this.',
  },
  'home.reportThanks': { desi: "Report review ke liye bhej di.", street: "Report sent for review." },
  'home.blockConfirm': { desi: "Block karna hai? Inki posts aur replies tumhari feed se hide honge.", street: "Block this author? Their posts and replies will be hidden from your feed." },
  'home.feedUpdated':     { desi: 'Feed update ho gayi.', street: 'Your feed has been updated.' },
  'home.categoryFilter':  { desi: 'Category chhantni',   street: 'Category filter' },
  'home.voteLabel':       { desi: 'Vote',                street: 'Vote' },

  // ── bookmarks page ──────────────────────────────────────────────────
  'bookmarks.title': { desi: "Saved", street: "Saved" },
  'bookmarks.subtitle': { desi: "Useful posts, baad ke liye. Sirf tum dekh sakte ho.", street: "Useful posts for later. Visible only to you." },
  'bookmarks.kicker': { desi: "Saved posts", street: "Saved posts" },
  'bookmarks.heading': { desi: "Saved for later", street: "Saved for later" },
  'bookmarks.emptyTitle': { desi: "No saved posts yet", street: "No saved posts yet" },
  'bookmarks.emptyBody': { desi: "Jo useful lage, save kar lo.", street: "Save a useful post to find it here later." },
  'bookmarks.browse': { desi: "Feed dekho", street: "Explore the feed" },
  'bookmarks.loading': { desi: "Saved posts load ho rahe hain", street: "Loading saved posts" },
  'bookmarks.loadError': { desi: "Saved posts load nahi hue", street: "Could not load saved posts" },
  'bookmarks.retryCopy': { desi: "Dobara try karo. Tumhare saved posts wahi hain.", street: "Try again. Your saved posts are still there." },
  'bookmarks.retry': { desi: "Dobara try karo", street: "Try again" },

  // ── messages list ───────────────────────────────────────────────────
  'messagesList.title':   { desi: 'Inbox',             street: 'Inbox' },
  'messagesList.subtitle': {
    desi: 'Anonymous DMs. Identity tumhare haath mein.',
    street: 'Anonymous direct conversations. Your identity stays in your control.',
  },
  'messagesList.kicker':  { desi: 'Baatcheet',         street: 'Threads' },
  'messagesList.heading': { desi: 'Tumhari chats',      street: 'Your chats' },
  'messagesList.emptyTitle': { desi: "No chats yet", street: "No chats yet" },
  'messagesList.emptyBody': { desi: "Kisi profile se conversation shuru karo.", street: "Start a conversation from a profile." },
  'messagesList.noMessages': { desi: 'Abhi kuch nahi bola', street: 'No messages yet' },

  // ── messages thread ─────────────────────────────────────────────────
  'messagesThread.fallbackTitle': { desi: "Messages", street: "Messages" },
  'messagesThread.subtitle':      {
    desi: 'Anonymous aur niji. Sirf tum aur dusra bandaa dekh sakte ho.',
    street: 'Anonymous and private. Messages are only visible to you and the other person.',
  },
  'messagesThread.back':          { desi: 'Wapas',      street: 'Back' },
  'messagesThread.placeholder':   { desi: 'Kuch likho...', street: 'Type a message...' },
  'messagesThread.chatWithPrefix': { desi: "Chat with", street: "Chat with" },
  'messagesThread.auraSuffix':    { desi: 'waqar',      street: 'cred' },

  // ── notifications page ──────────────────────────────────────────────
  'notifications.title': { desi: "Notifications", street: "Notifications" },
  'notifications.subtitle': { desi: "Replies, votes aur messages ki updates.", street: "Updates on your replies, votes and messages." },
  'notifications.kicker': { desi: "Activity", street: "Activity" },
  'notifications.unreadSuffix': { desi: 'nayi',           street: 'unread' },
  'notifications.markAll':   { desi: 'Sab padh liya',     street: 'Mark all read' },
  'notifications.emptyTitle': { desi: "You’re all caught up", street: "You’re all caught up" },
  'notifications.emptyBody': { desi: "Nayi activity yahan dikhegi.", street: "New activity will appear here." },

  // ── self profile page ───────────────────────────────────────────────
  'profileSelf.title': { desi: "Your profile", street: "Your profile" },
  'profileSelf.subtitle':    {
    desi: 'User, pins, waqar history aur blocks — sab yahin.',
    street: 'Your account, pins, cred history, and blocks all live here.',
  },
  'profileSelf.auraLedger': { desi: "Aura activity", street: "Aura activity" },
  'profileSelf.editorKicker': { desi: 'Profile editor',   street: 'Profile editor' },
  'profileSelf.editorHeading': {
    desi: 'Logon ko dikhne wali pehchaan tune karo',
    street: 'Adjust the identity people see',
  },
  'profileSelf.saveProfile': { desi: 'Save karo',         street: 'Save profile' },
  'profileSelf.saving':      { desi: 'Save ho raha...',   street: 'Saving...' },
  'profileSelf.statStories': { desi: "Posts", street: "Posts" },
  'profileSelf.statReplies': { desi: "Replies", street: "Replies" },
  'profileSelf.statAura': { desi: "Aura", street: "Aura" },
  'profileSelf.username':    { desi: 'Username',          street: 'Username' },
  'profileSelf.bio': { desi: "Bio", street: "Bio" },
  'profileSelf.pronouns':    { desi: 'Pronouns',          street: 'Pronouns' },
  'profileSelf.age':         { desi: 'Umar',              street: 'Age' },
  'profileSelf.profileImage': { desi: 'Profile image URL', street: 'Profile image URL' },
  'profileSelf.blocksKicker': { desi: 'Chup kiye',        street: 'Blocks' },
  'profileSelf.blocksHeading': {
    desi: 'Tumhari feed se hatae huey log',
    street: 'People hidden from your feed',
  },
  'profileSelf.blocksActive': { desi: 'active',           street: 'active' },
  'profileSelf.blocksEmptyTitle': { desi: 'Koi chup nahi kiya', street: 'No blocks yet' },
  'profileSelf.blocksEmptyBody': {
    desi: 'Jab kisi ko chup karoge, wo yahan milega — turant wapas bhi kar sakte ho.',
    street: 'When you block someone, they appear here for quick release.',
  },
  'profileSelf.unblock':     { desi: 'Wapas lao',         street: 'Unblock' },
  'profileSelf.postsKicker': { desi: 'Haal ke qisse',     street: 'Recent drops' },
  'profileSelf.postsHeading': { desi: 'Tumhari publish ki feed', street: 'Your published feed' },
  'profileSelf.auraSuffix': { desi: "Aura", street: "Aura" },
  'profileSelf.refreshed':   { desi: 'Profile refresh ho gayi.', street: 'Profile refreshed.' },
  'profileSelf.saveFailed':  { desi: 'Save nahi hua.',    street: 'Save failed.' },
  'profileSelf.loadFailed':  { desi: 'Profile khul nahi raha.', street: 'Unable to load profile.' },

  // ── search page ─────────────────────────────────────────────────────
  'search.title': { desi: "Search nearby", street: "Search nearby" },
  'search.subtitle': { desi: "Posts, places aur local recommendations.", street: "Posts, places and local recommendations." },
  'search.sidebarPlaces':  { desi: 'Jagah se ghoomo',    street: 'Explore by place' },
  'search.sidebarTags':    { desi: 'Rang badal',         street: 'Tag cloud' },
  'search.placeJump':      { desi: 'Kisi jagah pe jao',  street: 'Jump to a specific location' },
  'search.atlasKicker':    { desi: 'Atlas mode',         street: 'Atlas mode' },
  'search.resultsHeading': { desi: "Results", street: "Results" },
  'search.panelKicker':    { desi: 'Search',             street: 'Search' },
  'search.resultsFor':     { desi: 'Results for',        street: 'Results for' },
  'search.allStories':     { desi: 'Saari posts',        street: 'All posts' },
  'search.minLetters':     { desi: 'Kam se kam 3 akshar likho.', street: 'Type at least 3 letters to search.' },
  'search.mapHeading':     { desi: 'Sheher ka naksha',   street: 'City map exploration' },
  'search.mapDisabled':    { desi: 'Naksha band hai.',   street: 'Map disabled.' },
  'search.emptyTitle':     { desi: 'Abhi kuch nahi mila', street: 'No results yet' },
  'search.emptyBody':      {
    desi: 'Halka term try karo ya sidebar se koi trending jagah pakdo.',
    street: 'Try a broader term or jump into a trending place from the sidebar.',
  },
  'search.reportPrompt':   { desi: 'Moderators ko kya bataun?', street: 'What should moderators know?' },
  'search.reportSent':     { desi: 'Report bhej di.',    street: 'Report sent.' },
  'search.blockDone':      { desi: 'Chup kar diya. Ghoom refresh.', street: 'Blocked. Explore refreshed.' },
  'search.error':          { desi: 'Abhi ghoom nahi paa rahe.', street: 'Unable to explore right now.' },

  // ── place page ──────────────────────────────────────────────────────
  'place.subtitle': { desi: "Is place ki posts aur conversations.", street: "Posts and conversations at this place." },
  'place.sidebarTitle':    { desi: 'Jagah ki jhalak',    street: 'Place snapshot' },
  'place.sidebarCopyPrefix': { desi: 'qisse is jagah se', street: 'drops from this place' },
  'place.panelKicker': { desi: "Posts", street: "Posts" },
  'place.panelHeadingPrefix': { desi: 'Har qissa jo juda hai',  street: 'Every drop anchored to' },
  'place.showMap':         { desi: 'Naksha dikhao',      street: 'Show map' },
  'place.showList':        { desi: 'List dikhao',        street: 'Show list' },
  'place.emptyTitle': { desi: "No posts here yet", street: "No posts here yet" },
  'place.emptyBody': { desi: "Know this place? Apna experience share karo.", street: "Know this place? Share your experience." },

  // ── login page ──────────────────────────────────────────────────────
  'login.title':           {
    desi: 'Login marzi ki baat — pehchaan tumhari rahi',
    street: 'Login is optional, identity stays in your control',
  },
  'login.subtitle':        {
    desi: 'Sheheri hamesha anonymous use kar sakte ho. Google login sirf account sessions aur devices mein continue karne ke liye hai.',
    street: 'You can use Sheheri anonymously forever. Google login is only for account continuity across sessions and devices.',
  },
  'login.oauthHeading':    { desi: 'Google OAuth',       street: 'Google OAuth' },
  'login.oauthEnabled':    {
    desi: 'Is deployment pe Google OAuth on hai. Abhi connect kar sakte ho.',
    street: 'Google OAuth is enabled for this deployment. You can connect now.',
  },
  'login.oauthDisabled':   {
    desi: 'Abhi Google OAuth config se band hai. Anonymous mode pura chalta hai.',
    street: 'Google OAuth is currently disabled by configuration. Anonymous mode still works fully.',
  },
  'login.continueGoogle':  { desi: 'Google se chalo',    street: 'Continue with Google' },
  'login.missingEnv':      {
    desi: 'Backend env daalo: `GOOGLE_OAUTH_ENABLED=true`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`.',
    street: 'Enable these backend env vars: `GOOGLE_OAUTH_ENABLED=true`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`.',
  },
  'login.backToProfile': { desi: "Back to profile", street: "Back to profile" },
  'messages.kicker': { desi: "Messages", street: "Messages" },
  'home.composePrompt': { desi: "Kya scene hai?", street: "What’s happening nearby?" },
};

export function resolveString(key: string, lang: LangMode): string {
  const entry = STRINGS[key];
  if (!entry) return key;
  return entry[lang] ?? entry.desi ?? key;
}
