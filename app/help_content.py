"""Localized instructions for the public help page."""

# Display order and intrinsic dimensions of the annotated screenshots.
HELP_TOPICS = {
    "login": (904, 374),
    "telegram": (672, 488),
    "wishlists": (672, 1184),
    "sharing": (600, 508),
    "events": (960, 545),
    "ignore": (960, 688),
    "results": (960, 828),
}

GUIDES = {
    "en": {
        "title": "Help",
        "intro": "How to set up a gift exchange or share a wishlist on its own.",
        "topics_label": "Topics",
        "language_label": "Guide language",
        "sign_in": "Sign in",
        "topics": {
            "login": (
                "Sign in",
                "On the home page, choose “Sign in with Google” and select a Google account "
                "with a verified email. You’ll land on your Dashboard.",
                "The arrow points to Sign in with Google.",
            ),
            "telegram": (
                "Connect Telegram",
                "Open your avatar menu → Telegram → “Open Telegram Bot.” In Telegram, "
                "tap Start to connect and receive event notifications.",
                "The arrow points to Open Telegram Bot on the connection page.",
            ),
            "wishlists": (
                "Create a wishlist",
                "Go to Wishlists → Create wishlist. Enter a title and use “+ Add item” for each gift idea. "
                "Use “−” to remove an item. Choose “Add link” to open the optional URL field. "
                "You can set a price range or leave shopping tips in “Additional info.” "
                "Save with “Create Wishlist.”",
                "Arrows point to Add item, the minus button that removes an item, and Add link.",
            ),
            "sharing": (
                "Share a wishlist with friends",
                "In Wishlists, open “Share link” and copy the address from the new tab. "
                "Send it in Telegram, another chat, or email. Anyone with the link can view it without signing in or joining an event.",
                "The arrow points to Share link below the wishlist.",
            ),
            "events": (
                "Create or join an event",
                "In Events, choose “Create event.” Add a name, a participant count, and an optional "
                "budget, then send friends the join link or invite code. To take part, join the event "
                "yourself if you’re hosting. If you’re invited, sign in first, then open the link or enter "
                "the code in Events → Join an event. "
                "Choose a saved wishlist or enter one for this event.",
                "The arrows point to Join an event and Create event on the Events page.",
            ),
            "ignore": (
                "Ignore someone and run the draw",
                "On the event page, find Participants. Select the circle next to the person you want to skip, "
                "then click “Save Ignore choice.” Only you see the “Ignore” badge. To clear your choice, "
                "select “No one” and save again. Once everyone has joined with a wishlist, the host clicks "
                "“Run draw” at the top of the event page and confirms. If the choices block the draw, "
                "participants can change or clear a choice before the host tries again.",
                "Arrows point to the selected participant, Save Ignore choice, and the host’s Run draw button.",
            ),
            "results": (
                "Find your draw result",
                "After the draw, open Events → Past events and select the event to see "
                "its details, your assigned recipient, and their wishlist. If you connected Telegram, "
                "the bot also sends your result.",
                "The arrow points to the assigned recipient in Draw result. Their wishlist is below.",
            ),
        },
    },
    "uk": {
        "title": "Довідка",
        "intro": "Як організувати обмін подарунками або поділитися списком бажань окремо.",
        "topics_label": "Теми",
        "language_label": "Мова довідки",
        "sign_in": "Увійти",
        "topics": {
            "login": (
                "Вхід",
                "На головній сторінці натисніть «Sign in with Google» і виберіть обліковий запис "
                "Google із підтвердженою електронною адресою. Відкриється ваша панель Dashboard.",
                "Стрілка вказує на кнопку Sign in with Google.",
            ),
            "telegram": (
                "Підключення Telegram",
                "Відкрийте меню профілю, натиснувши на аватар, і виберіть Telegram → «Open Telegram Bot». "
                "У Telegram натисніть «Почати», щоб підключити акаунт і отримувати сповіщення про події.",
                "Стрілка вказує на кнопку Open Telegram Bot на сторінці підключення.",
            ),
            "wishlists": (
                "Створення списку бажань",
                "Перейдіть до Wishlists → Create wishlist. Введіть назву й натискайте «+ Add item», "
                "щоб додати кожен подарунок. Кнопка «−» видаляє подарунок, а «Add link» відкриває "
                "необов’язкове поле для посилання. Вкажіть діапазон цін або "
                "залиште поради щодо покупок у полі «Additional info». Збережіть список кнопкою «Create Wishlist».",
                "Стрілки вказують на кнопку Add item, кнопку видалення «−» і кнопку Add link.",
            ),
            "sharing": (
                "Як поділитися списком із друзями",
                "У розділі Wishlists відкрийте «Share link» і скопіюйте адресу з нової вкладки. "
                "Надішліть її в Telegram, іншому месенджері або електронною поштою. Будь-хто з посиланням "
                "зможе переглянути список без входу в акаунт і без участі в події.",
                "Стрілка вказує на посилання Share link під списком бажань.",
            ),
            "events": (
                "Створення події та участь",
                "У розділі Events виберіть «Create event». Вкажіть назву, кількість учасників і, за бажанням, "
                "бюджет. Надішліть друзям посилання або код запрошення. Якщо ви організатор і теж хочете грати, "
                "приєднайтеся до своєї події. Якщо вас запросили, спочатку увійдіть, а потім відкрийте "
                "посилання або введіть код у "
                "Events → Join an event. Виберіть збережений список бажань або додайте список для цієї події.",
                "Стрілки вказують на кнопки Join an event і Create event на сторінці Events.",
            ),
            "ignore": (
                "Як виключити учасника та провести жеребкування",
                "На сторінці події знайдіть список учасників (Participants). Позначте кружечок біля імені "
                "людини, яку хочете виключити зі свого жеребкування, і натисніть «Save Ignore choice». "
                "Позначку «Ignore» бачите лише ви. Щоб скасувати вибір, позначте «No one» і збережіть зміни. "
                "Коли всі приєднаються й додадуть списки бажань, організатор натискає «Run draw» угорі "
                "сторінки події та підтверджує жеребкування. Якщо через вибір учасників жеребкування неможливе, "
                "вони можуть змінити або скасувати свій вибір, а організатор може спробувати ще раз.",
                "Стрілки вказують на вибраного учасника, кнопку Save Ignore choice і кнопку Run draw для організатора.",
            ),
            "results": (
                "Як переглянути результат жеребкування",
                "Після жеребкування відкрийте Events → Past events і виберіть подію, щоб побачити її деталі, "
                "ім’я отримувача вашого подарунка та його список бажань. Якщо ви підключили Telegram, бот також "
                "надішле вам результат.",
                "Стрілка вказує на ім’я отримувача в розділі Draw result. Нижче видно його список бажань.",
            ),
        },
    },
    "ru": {
        "title": "Помощь",
        "intro": "Как организовать обмен подарками или поделиться списком желаний отдельно.",
        "topics_label": "Темы",
        "language_label": "Язык справки",
        "sign_in": "Войти",
        "topics": {
            "login": (
                "Вход",
                "На главной странице нажмите «Sign in with Google» и выберите аккаунт Google с подтверждённым "
                "адресом электронной почты. Откроется ваша панель Dashboard.",
                "Стрелка указывает на кнопку Sign in with Google.",
            ),
            "telegram": (
                "Подключение Telegram",
                "Нажмите на аватар и выберите Telegram → «Open Telegram Bot». В Telegram нажмите «Начать», "
                "чтобы подключить аккаунт и получать уведомления о событиях.",
                "Стрелка указывает на кнопку Open Telegram Bot на странице подключения.",
            ),
            "wishlists": (
                "Создание списка желаний",
                "Перейдите в Wishlists → Create wishlist. Введите название и нажимайте «+ Add item», "
                "чтобы добавить каждый подарок. Кнопка «−» удаляет подарок, а «Add link» открывает "
                "необязательное поле для ссылки. Укажите диапазон цен или "
                "оставьте советы по покупке в поле «Additional info». Сохраните список кнопкой «Create Wishlist».",
                "Стрелки указывают на кнопку Add item, кнопку удаления «−» и кнопку Add link.",
            ),
            "sharing": (
                "Как поделиться списком с друзьями",
                "В разделе Wishlists откройте «Share link» и скопируйте адрес из новой вкладки. "
                "Отправьте его в Telegram, другом мессенджере или по электронной почте. Любой, у кого есть "
                "ссылка, сможет просмотреть список без входа в аккаунт и участия в событии.",
                "Стрелка указывает на ссылку Share link под списком желаний.",
            ),
            "events": (
                "Создание события и участие",
                "В разделе Events выберите «Create event». Укажите название, число участников и, при желании, "
                "бюджет. Отправьте друзьям ссылку или код приглашения. Если вы организатор и тоже хотите играть, "
                "присоединитесь к своему событию. Если вас пригласили, сначала войдите, а затем откройте "
                "ссылку или введите код в "
                "Events → Join an event. Выберите сохранённый список желаний или добавьте список для этого события.",
                "Стрелки указывают на кнопки Join an event и Create event на странице Events.",
            ),
            "ignore": (
                "Как исключить участника и провести жеребьёвку",
                "На странице события найдите список участников (Participants). Отметьте кружок рядом с именем "
                "человека, которого хотите исключить из своей жеребьёвки, и нажмите «Save Ignore choice». "
                "Отметку «Ignore» видите только вы. Чтобы отменить выбор, отметьте «No one» и сохраните изменения. "
                "Когда все присоединятся и добавят списки желаний, организатор нажимает «Run draw» вверху "
                "страницы события и подтверждает жеребьёвку. Если из-за выбора участников жеребьёвка невозможна, "
                "они могут изменить или отменить свой выбор, а организатор может повторить попытку.",
                "Стрелки указывают на выбранного участника, кнопку Save Ignore choice и кнопку Run draw для организатора.",
            ),
            "results": (
                "Как посмотреть результат жеребьёвки",
                "После жеребьёвки откройте Events → Past events и выберите событие, чтобы увидеть его детали, имя "
                "получателя вашего подарка и его список желаний. Если вы подключили Telegram, бот также "
                "пришлёт вам результат.",
                "Стрелка указывает на имя получателя в разделе Draw result. Ниже виден его список желаний.",
            ),
        },
    },
}
