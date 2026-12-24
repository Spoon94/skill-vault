"""hao — tiered agent collaboration CLI: name pool parser.

Parses references/names.md into NAMES: {group: {theme, keywords_zh, keywords_en, names}.
Also exports RESERVED (hao/herdr reserved words) and GRAY (sensitive words).
"""
import hashlib
import os
import re

_RESERVED_STR = (
    "wait done list read test agent name ask clear doctor suggest status export import "
    "restore pane idle working blocked unknown hat hao herdr task token scope label role "
    "machine session tab workspace terminal send prompt focus split close attach config "
    "input layout move resize server start swap update open report view watch cancel abort say result"
)
RESERVED = set(_RESERVED_STR.split())

CLI_KIND_NAMES = frozenset({
    "agy", "amp", "claude", "cline", "codex", "copilot", "cursor", "devin",
    "droid", "gemini", "ghcs", "grok", "hermes", "kilo", "kimi", "kiro",
    "letta", "maki", "mastracode", "muse", "omp", "opencode", "pi", "qoder",
    "qodercli", "qwen",
})

_GRAY_STR = """
abbey abuse altar ambush angel arabic arson attack babel ballot
beard bigot bless blood booze brandy brawn bruise brutal bullet
bully cartel censer censor chant chapel chaste cheat church cigar
clash claw cleric clod clown combat corona corpse corset coven
crack creed creep cringe crook crude crush cuddle cull cult
curfew curse cynic cyril demon despot devil diet dogma dove
druid drunk dunce evil fairy faith farsi felon filth fraud
genie grace greek gulag hangul hanzi harm hatred hebrew heresy
hindi hira hurt idiot imam jinx junta kana kanji karma
lamb latin liar loot mafia magic maim malice maori mercy
monk moron mosque murder noose nuke oath occult pagan pardon
pinyin pistol plague poison pope prayer priest psalm purge putsch
rabbi racist rebel regime revere revolt rifle riot ritual roman
rune saint satan savage scum sect senate sexist shaman shrine
sigil skull slay smoke sniper spell spirit stab tamil tarot
telugu temple thai thief thug trash tyrant urdu vape venom
vice vodka voodoo whisky witch zodiac zulu
"""
GRAY = set(_GRAY_STR.split())

GRAY_DIGESTS = frozenset({
    "0033728f0fbc83a0f0226d91bb063540d6d0158c0bbfa1620ae5b95b10f82932",
    "01b3c1269215e1a058e7826eb2328ca23bb27e3f7fed88dfbd30141b4d7a086c",
    "02cf1cce1b9414df96996756be90dc9f025acfd806a060a07ae5bcf5b133fe12",
    "033634443e996c3034f2accd8e341f75d4e6feedf82cb56af2b6b91c2764b2a2",
    "04c2998f3d458c7724f8f3dde10dd431b4f2103e71db8b1e39aa2093f5c32e54",
    "0508a634445d401652d06013cdcc95183ab78c58e406cfec6dc58a395958ef2b",
    "0631a609edb7c79f3a051b935ddb0927818ebd03964a4d18f316d2dadf216894",
    "083280ea67396bde2df5fde1839b36f48ab94fc6fbd978983b9a50cd59466a05",
    "084328c53a9de563b83b23b6f500521ff442af7cfe60f104574c2c8cce22cf2a",
    "08a841e996781e9e77d30a4e4420a8f501a280b00624e6d1224bf54aaff73eba",
    "092136e376e17ab5843512b0633bcbf7ded1e5053db3335ac42a13b256075c65",
    "095080134d6cf49aaf01e28d77cf9999d13eb5634bf828f5e5e7a473bed9ff5d",
    "0951caa80b9471303f1083ade660ee9fed505ad8146dc51db38c0f75d05bcf76",
    "0a00a0ae2c50e2878de1dede3f5dc7625067ea590368e540752fa8bdeb25eee0",
    "0a16bea95629a2ec8fb2130dcbdba94da76771f3abeec3df0514fc8f8c960745",
    "0bc62ee1b8b618c67ea8d8fc668a8f558b6c07156c235a1f911970b0cc254d79",
    "0c13b4d7636069e5987cd200a2943bc97319a6d46f4c30b9123aaa77dc1f552c",
    "0ebdc3317b75839f643387d783535adc360ca01f33c75f7c1e7373adcd675c0b",
    "0f31618ba0cf91b57d27828e837d85bbfc6604fdedb5eb85a8e52562c2c8ac6b",
    "102626eace2d12939928583069428230227ca3b4ac67e622d0cec1ee9bd6e5b9",
    "119309d5a6c07dbba0744624d64296baea3891b7bd4e8d2622444af3399919f7",
    "11cf8376a1575fdcbe1c9f16d01460a2d98623c91c44d82dc72da03379849f0e",
    "120f6e5b4ea32f65bda68452fcfaaef06b0136e1d0e4a6f60bc3771fa0936dd6",
    "12246ef4801bc0ca82cb07c2f0cddf15cb991cb5c61ba7d56c869a9fc2f55fa7",
    "12a667c9be6ff8f665d2e9163f3b96422e8025ef238817ec8101c17a23f1a4c3",
    "12e90b8e74f20fc0a7274cff9fcbae14592db12292757f1ea0d7503d30799fd2",
    "130229cd36251accf673a6bbd04ae063a6f1f8aa92bda3bec573b679d79f75e5",
    "139090d3c652ce9e586a2858c81e503f126f9052da917a95b4422ca3bc97fd89",
    "13a465fc6616da8d2afacaf00a8276aa841662820f9337de127f815ee71cc55d",
    "1562eaac7df818a8530deb4a4f3907ec23c4399c80b434f63639abb1f626160d",
    "158869a97379229b7681efae9d7f9c9214134e836d649ba53477c0c111414d59",
    "161e3ca9f09ebf25c67a1765d75ee1b6acab5aa9964247a2aba985a656bf5287",
    "16ea09fc78ca83ca502cbcf2377acdf280bf18f61e259153f0868405eedab5ef",
    "1762db3606217c6c162fcdd919e839d84a641786ef51f2caa018a886c9d3821f",
    "18a96fb4e49cd0e172a6831c0005dda57f4cfb007c8fa0ccf5b57f3086e35376",
    "1c076794b62955302a89b286a776170975059657387f87124af7935c68aa39d9",
    "1ef393f2c0772064cae9403f23e7f8fc6d49bb2939f463f23c4e637231e84da4",
    "2189c0ed714f0c54ea91fc1d8355e3b1d68723a4fb580e99b088651c80a50f26",
    "22082517effcaaaaaea04b2f469ee45bfeeb654cf78129e68ec7d181009f5164",
    "2415f50d4aa44c1aeefdee019793fce717601a184ab1f140c0af1a03c2e4b8ac",
    "249dc54f04e8c635d90121519b23214d62bf91c4f28edc27ec8c989bc897de70",
    "24cba1263475f27eeaff3b93904b004006720194f2f3c60e7613f109127a4ebb",
    "25390976ce87338abd7440a4d0c20ab371f310e7ba3d024cfd3c48247423d65a",
    "2602edca26c865111d68e6d988b0fa3a2f48b659dc3a488a79f9aae58acaafe7",
    "262f86db0ac788ad9c3c7cd7aa6b1df5388cfe9df8407b8aa5c4c06d67ecf493",
    "278f2830b544e3f31c1cee0475a7a27d363f88af03294018a2492937c3fe7ecb",
    "279f48a40a75a9cc4dd8dc97cdcfdfa640090121fbf0fdcee61f428994eedbbc",
    "27a45e0e86761a80382465e34873638bf7a4821d0e3258ce713ad2ed99499f76",
    "28561c6b68fca875e23c3e7832ec04e9de88fc97ca07420b7855fc4abd9438c9",
    "288b1ccf160b882f4164449d1367dbb38f5a2f3c666f08bf0632426b00c97077",
    "298bab1136dcde8c0157190fa5374cbf36c33f79b13a7597da8027c5afe8dc31",
    "2a6937d721b14cdd7331c1ad1caf6a3cfa37a266650807101d44cdcd0acb132f",
    "2c32c156cf1a3222050eef93084b4790d961fb6b054990ff85b3f7af4ae147ec",
    "2c598436e5575a5769b69986014588d52c2698414b623e81b2e776766c30eaba",
    "2da888fb5e7c5a6fcbdb8ab2feee2fd02517da7df67c1248111d6d8982c06a3e",
    "2ead048a1332fa96ee40ab9d1a77cb77ffa7c769b962346becbf6bb4e6de371f",
    "2f34b7a451c629020abca0f194f78f61a08d2b96c4dae92a3b9bbde9794f7ed8",
    "30e502cd7091cb0663831be564a24cd7d55998437bcc56cf280e9835a86d4666",
    "3187bd6574383be789df9693f757ce19e0c17bfccf124028f363d9403ba89046",
    "380c97e6c5588cdd3b7d4a1fea36b56dca8d3c05ab0b5ea78922d4152bbb967e",
    "38e64378dcc97326eee8d9608468bfb2e79a7e47251fd2459ab5c5b3adb17821",
    "3d89dcf88b061712627daf7cc4ecec17a46451ba7cd434456a4370d2dc8d6a0b",
    "3e6e04dd57c98bcf3f1b4d8a38cd91f612b5ae76bf8d3744ef0810688248d606",
    "3f53a45ae6a039d4e9c703a0de6184b51f5ac3d72767362be16806abb90cfc08",
    "3f8aba3c3cfaa6ac99a153834438bc43e595e62c59c4385b4c1f9e31ed495eaa",
    "408c7c5887a0f3905767754f424989b0089c14ac502d7f851d11b31ea2d1baa6",
    "40f2d5de4a4456e3ac91fdfedf72b2bc2cf9bcb8300ff15a9f9e88439eff4a56",
    "4140197ec7959b1c0674de1ee3c6d3f542c371276e2518427e0ad89e5c30f804",
    "433ba006fac9dc593ec62f04c052f1f08ec7beb0371c5f192404fa26c791e6e0",
    "45d866ee3730981a79a37144824ed80c9872bc05acb21412c134189d76db836d",
    "45fb7c3b72b6856c19294af27110b364b22177ebbae8d7b686378a3daeac678b",
    "46a11f1333d6b2079f8da41e63d810406e9de5b6eb18c80f434f6c79da1f525b",
    "473ec7ab1e08600fc028c71f335d7741d724301ab433d3e884319b204a510c0d",
    "4bb60e47e119588e2082815ed6c8bebd6a3536305a43ea7df6b3c927b7b638ff",
    "4c799454ccf37279d378848bf41ad9ee12cc4f3d2a4740a54b42412c36af60c0",
    "4d7a59061bf78add2ec5598a00a86ae2fa554d99c20e7cbfde6c1ab7025027a4",
    "4f5b0749e4c81d7adaf3ccf8b65a0e5e9714ee354bd480e4e40eff197aa33603",
    "5057cf18ab037c7f9844f0db368995ff44dce9e349beba6cdc16e41962d4d9d1",
    "50c0152c2952082aeaf427885a2f617d67cf6de183a8816c0955ea5b875a216b",
    "517ae3f73216da641d8d3187ca354fec7ffae8fd5f41feb40b3395fb40cb4bef",
    "522788b65f01ccc096a0e2f1147aeca5f4052ddd88059f3ec367ef14ae9f2183",
    "52f3141f5cb06025c96c6794e35f5611a578919d0deb4d934136acaba06d4b82",
    "5468b428a6b190fd0eb8cca34a8289aa0de51f854372d59bee91be91478fecef",
    "5667ef73dac709effcfdc518a98ea9238365ec62b0eb5f478392e28818a2efd5",
    "566f532d486c947709d3d0e6b7575af8380248db66dada211d58eb00ad585297",
    "5745d3cf0cfd2b37c7c2b028ca7e88be851f08701396a2bf2f87af60d0a4ea41",
    "59ae856cd788d0f57e39fdd66d421ba930cd89be4682de3aa36c22a2021a710d",
    "59cc3cb8a42973019cddacdee59e0aa7746ba6c203af78cefb453cb3a1b6610d",
    "5c8f52ca28966103ff0aad98160bc8e978c9ca0285a2043a521481d11ed17506",
    "5cae49b1fea5b5b969cdc931b8338968940c92309aa2339360cdd5c77be4a4ff",
    "5dfc942396b66b0147d9e3245fa2557b8b719c44b0d35c070f1570c292dec005",
    "635450503029fc2484f1d7eb80da8e25bdc1770e1dd14710c592c8929ba37ee9",
    "640f579e9e69353867408c467c369b71ad98c63c5c9311f84eae5dc3d57516d6",
    "648bad37aab87ba4b22b91c2ff97879e7df414092c39fd91783bebdb07c91e8d",
    "6556c1a58444e10f074e59b510fc392d61dd39d04227671272a61617dcecc094",
    "65961619eae0bfcd043bbc8f7035c36285d82baf20fc35a11fc0043415e9a6d6",
    "65ec920cb42d205741f85b4d7aeb8118ce39a6f5609311006ce0196bc9bd2483",
    "68fcdd78afb0c7b3d671da85513374ade37d091722d4eae13d15cd4e975cc8c0",
    "6ac3c336e4094835293a3fed8a4b5fedde1b5e2626d9838fed50693bba00af0e",
    "6adc452d6b74df402271a8d67ce0321e8f217fcf536804dbd0b6a80107a86fd7",
    "6c9d9f812df8c92abac66b3debe37580df358b6ecd807a5e28bd1a1bf7fdc484",
    "6ccffa4977d4246ed9de8ad27693e9802b50d105aae43730d06f1dc840ca6df5",
    "6eccae6877cf656aa30e3dca5cd966b41ea72f7108d2b76e39753222c431961f",
    "6ef6c1d5657944a39d0c80ba7c6438feecfb0929b0e53e832ebb7cf34fa31d41",
    "6f57cc42ff1b7eee7a19ff7646b0a840cd7d5b0ef90b6c6e274c702674be2ef5",
    "737dd1bca21d67a7c158ed425276b04581e3c2b1f209e25a7cff37d8cb333f0f",
    "76201e78aca720dbaf516d86d9342ad5b5d46f5badecf828eb9edfee8ab48a50",
    "76f0362224621511964aa1cce31b91afe626c9ac69c6aef7b7cc3993d6239df2",
    "7710e1b184cbc633d23324649f6f50c0650df3d2bbf939ed9e60763bd9610921",
    "77173ace11f118f4cfaaa33d7c35ec612a1ca67dae67d54a4a677a465124b087",
    "7902e27065cfa96f685ba02d8168505328e5046a6d39390fb24c0e5d780efa56",
    "796e43a5a8cdb73b92b5f59eb50610cea3efa8ce229cd7f0557983091b2b4552",
    "7b2bced04e30891109b5bcbf7dec399f710fa304efc53994d315f0b0a2bc19b0",
    "7bc671151cbfaee7f32cd56e86a87b0be30fde8dc72c7f236d3ab2ce42cddbd5",
    "7bff6f88e34bc65973d4b8599a5dafbeb81ba9dbf03bffb535962956c44c0b84",
    "7d445240c97cb8b39b22030981d77679608f91c7a4000e41a1794cde953a1846",
    "7d8c540d5aa32b36def8786ecbc53ffd7b9c511cb53a9878eeaf3f0d9e501447",
    "7e85c676fd97d370e2309003a5681bc4388306979b7db04c37c6fb0672891b6a",
    "7f5a9ba14cb89dc20e9001e41ba6f98fc1d4d71752a7407bcd082d52bb63465c",
    "7fdd922ef3de1581de51a04f8c4b6c150b5700dc410b3f197264e430a451da61",
    "805c0cdff876faad854cd1e165694e85af9f156250676d281e808f9e2279a484",
    "818d76d6586437a090e70b6eaa513a4a17288e86be78ff5f4486696019e9a0a4",
    "83ebccea9fff4079ead732d05b9a762edbcda1cf3eab78bc7f3512abed918ab0",
    "84e55012eb2a2e52f09deddcd310d4a34e70c95ef01e9fdf486a117eae26b50c",
    "84f2a8fd4c6ef4fe4764750e6f1c90b2d9ddb93ec101b109c669dfbb6846bdd0",
    "8563d0d12f13ad2504d0835aa3485f7f7185b02656621ae540a1b0d58b8d6a48",
    "85fc17f7069acd39a5c636cd0a6530651096128da447959f5e250824857dc559",
    "867d78976655050c6f3621a708b12be3eec80af71355b97bae7a6e50e52b3a1d",
    "886d51e97ad7931d0d2af8439ca6d9e4887e3c2b469ed247cbd68ceb3649ccde",
    "88904180b8e1d6cb71878cb38ab8d8da49a1a3d74a0c54ae8dc9c3009ead6ed9",
    "89133bc00e9b3eb8698d9b7660f45f0eb060a8d7272db6c99af712699bfcc71f",
    "898fa2c627354c20bf3c7a81460fc5be1ec10a085ce90ca61077782c8e908be9",
    "8a1c4dba781ac7028b2ef429fd6fc683b51497b75686a14a3a95f7cbe30d7600",
    "8a741eb9c8922e9e08fc1b0538535461c44d22bd48e1ed6bd7424f3fe7d78745",
    "8ac21972b8c1d790c9ca094732c6878acfbb0b8e467fc333a326dad1dda399e4",
    "8be2978e343799a3747a31957706009d207d6a3de7978e63f00b2a41cc99355f",
    "8c5c04391361cbf4afd74c5ed8101ea4af881c4ee3b3df1d5b3716a19b1a834d",
    "8ca2dcb0199b28f9b0db819c35774dd0435e6d784e5e8eedb4a56a805fc09330",
    "8d3aa1a6f227d714692a9d5a7fbbda496fb09f17f7207a11ffd0a4cca6cf35b7",
    "8e54e61317e834caa28eef652448fe5db86faf0842e447758bf72efd4f5a21dd",
    "8f5083e3e5c7dc8932f2bf58212f963f3a44752618c96297f82623f736c52738",
    "8fa4f2f945ab98adff4417479f0a350981e28cd10662379f7cf1807e04ea8d9c",
    "90a6d53df47e4097ad65833c01eba6203665b93a60b00a848edbcc3ac53d605d",
    "90d784c3651dd5970e583cf15a7c70d3fe70cfdb62201f55f49f39602b8335f1",
    "91204cd254d5081532ef8d37128ebd48444adf4fcc0a9b2e7c47d4eb349db59d",
    "915320dfdd5b3b49a99bc9d67d33458b52cc7f59b4c33340ab3822d80e494a93",
    "9156dd2db0e3331e24ece5ebf0aa5b26e436d2a1433363b684319a433a1f3a19",
    "938b345cbdb06fd5ff6c3c2817c12f7b6ecba579640cdde2c37078dcaa543487",
    "93ff074ca77b5f7e61e63320b615081149b818863599189b0e356ec3889d51f7",
    "94a2b576a9f577e9a44f8df953328c8fe5caaa973be11c33276faaeeb6b297ce",
    "967e1a8516f4f6c95321c0847894d4f1783cbb8c2b145b522f77094b260e0530",
    "982945308d3682d16636fd628c314e293499e99c00120acd9b693f5ab16e1648",
    "984979b9928ae8d8622286c4a9cd8e99d964a22d59ed0f5722e1733eb280e635",
    "986c99004163a6c5155bbd2bfadc37bee9e279b73c669211f432910425b8e6dd",
    "98b52c4b6b7d1f48e7477a5ccc10955dd195d0ac5a38c8281bfeb08762634909",
    "99e367bcad7a502f3b7b2d0fe83ee65c16d44173e9425517c74d3c4c0f20fefb",
    "9a1c2b0b42196c3e24ca742593e26b29221915adc239fb158ebb4cd43d0b32c1",
    "9ae315a94e428a7ee3b5e48adae6541965d93b86acf10ffa1c45b93b6fe577b4",
    "9ddcab3ac3610db0f0304fee83297946ced6c9c8a2b0032e7d85329a74de65e7",
    "a02d538d50989a60bd74402f65db21f7ba02979efb1cd2ce54567cd79cd42340",
    "a2f257bd34b48cf32c56e82fb753acd316a097ffdaff7bd4956e4e82fa7ceffc",
    "a35de6b274b32e4f22b9024126c711dc079bfcc90610ae48026eae1490c7e2f5",
    "a3686065149555674b1b7a7d39e00f15d2f831a62b6a33d12f3a14b87c8d0c88",
    "a40ccba874d287993850065a1cb068e648e6162e5e959b6684a356c14a606faf",
    "a448294a6283de8a4438fdf1f5526cf406d41b6c738277d4546df716df709bed",
    "a54e71f0e17f5aaf7946e66ab42cf3b1fd4e61d60581736c9f0eb1c3f794eb7c",
    "a60a52382d7077712def2a69eda3ba309b19598944aa459ce418ae53b7fb5d58",
    "a63bf04f632c55295caf3d8e4453616bd0e88713d1595bac090f8834d43fc254",
    "a6c7243f0b715a267757a0bbcd068df869eb170b2d05222209c2f2c8280f31d1",
    "a6ee0e6b8b6a6ba1287f6d14dd0e97b37db9e1c1be07072c344957af0fa07506",
    "a76d588d0047e3b043406060ba6170e2313f46f15a084d680464f881f1efeeb9",
    "a7dfd819ed4e23417fd5d0a48cce595c954597fa6f48d0c0a0827d25f29e2357",
    "ab080737bac518b30720f4cc3012b53c6c9c3b444cb337cb2319b95f386fa099",
    "ab481f3ba5aeaca23d505731430d7056f3dee6747e6e15771e4923368a73ddd4",
    "ab7a47f8dca9966deb55190cf97959dfd8f02d12724bfa34cffa23f25aed8dd2",
    "ad505b0be8a49b89273e307106fa42133cbd804456724c5e7635bd953215d92a",
    "ad64e56f214e89dd1b2570e88877c66aa9c90f1d9dc2987a9acc9a85214709fc",
    "adacbdad39bf4aa914b041a15b9d2675398ef51ab489fc32f261f7c859d0a3b2",
    "af6b727e5b6db96c69ac6247b9e91e1eaab3cfa68562b30f1684b8517c1d7a25",
    "affc875700667e07a53bea72fdd1d946561a523a0bee0170daedc79151ad0526",
    "b04a8a40063584477f690200cb4262563f36068984ab4f53a51f26bf8e120215",
    "b294bb3a4b9a5a437347188b8e823d78bb43ac1f250d162628d1004610c00a2a",
    "b4b66e0d544df95a1501c27ab68699ba21eafeb1eb141da1959ef67d30fc35b2",
    "b690cdbe59f14b3be083db03237e04051abd85c4ffe35180723e9cb45cd3a519",
    "b768d89be3cdc9b8ddab8a30dec8ef0e3ca8a26f0a0a69a01b27621996337454",
    "b81d6dc25832a85433d9e08c4b12eba7a9664accdea29af03f6c8a6ee48cf82e",
    "b8b22aedc372aa891df895be9a7626e6d9ddc6d39ba85d202ca68de8c52ad782",
    "baa9c153079197ea131ce56cc01d84a76c25746fee31890f2c60e95558b6a0f2",
    "bb61ef40814ce34c1edf0edb609854be9793198a8f60b67d9fb26643c32281d3",
    "bdb1cc258d6976aafd3a0c3399dfff42a486e63a6948d8bc2e10e7c36fab7611",
    "c10f7266241b25aa87e0b98f5bfb4e7acddd6dd498afb63558ef7a49df50cf78",
    "c2c3b68b48832afd9a4dbdd474c1b6c81c8baecdb71446f9947dac72dd0fe93d",
    "c3de533e9b7fe63b79f648687a30d2861edd92fe7c3cd1f2c485e0a605367624",
    "c5fde5a3ea8156effd63def8520393c55c6bd8c622bc9dba5432c7708a97272c",
    "c6603565c5159fbe846a53e991829d452a1546d41150c0d3c73ddbd7f476ee0d",
    "c8e89882e23a1255c743948ab729b62667b8046b76873bcf3ba6475679bdb54c",
    "ca05283dee3556475da7995b7a7a47c203c28d55cc5f2c11b63553710e97e073",
    "cb098bd0f44e3ebc343496a6a30182b2fbb6b69c4e2605ea8519ed8a3c762589",
    "cb835c490922ac919ccb1f8a82dacda2341aa01a016fb9fca13b164047b1af1f",
    "cc02032349c833ac5e97bac094560ed40e09acf34cb1978ab7a9840b9bf15b4d",
    "ccb36736d8720940a0f3299a386c4ac1d6757bdbfff5eff408b9a847f9108641",
    "cdde3dde1b3f1e4ae4b43de3627dafdf5069511568d9b08c3fc3c8718fb58cab",
    "d010e0c629dd2659fe5afeeb97b30f254ea885e9296acd5d3a69a8abc5a0f74c",
    "d132e4bc948e1cc12383afe9439fdee37eaf63dba3041639c64739d93a601bfd",
    "d14b6c9eeebdd0d6db62dccd34678ab88e04e48a55e3029f5595ecf791c0381b",
    "d158be41db87d7055fa9548fe9c0e3cb685983fedb4f2d648d7a25c046d72d9d",
    "d4328f17fc46dfde5a0a2cbc09fd28abab29b0e63dba80133a212e2403361cf4",
    "d454f1c3bcb0d7eb3e8fad9d4295c74dcc4208513cf02d8c6e48a3e4b2d62eb2",
    "d5146a628707dbcb469fc1934710804498fead8eba70e99762bfc830fa4671a0",
    "d60384034b77c13c28402a35b432fb2a93a138a839a8f8f4d39d0262fb44651f",
    "d7532d770f573da97ed517884afffd60d5efedda99ca37a0f1e9c534b0cd3c23",
    "d75a838dc758ba17f28bd8dbac605cb70c35465263d5733164521de2f7ef7926",
    "d7c8fbed35270bfd99ac98384e756124b9e4c87fc9f57381f14a9ed70d43a3cb",
    "d84f691fc4981d9db5165238aef2b639a2969f75740236bfeebaf873ce162c67",
    "d9035738cefcf6ffe9a48bd5d94d73822d9b2a2879596681e6e625a77f6dca83",
    "d92f4cf1e2d7e8129d7536dda13e3b1898da728ee64e2f9566cb7c86619bbda5",
    "db10a7906121f4eaf1ea2e91a39ecd792fcc271635f8d1fb813c1a4bcee48f70",
    "dcd2ee35085fdfb0dc8cd7a468dea4bed0cd11a036a3e8ad6fca4ecaf34b8b99",
    "dd32831e9d5f3da30c303bff83974931551409ef690c5233c3923923162c95eb",
    "dd92623b0a4b255f87cc4aaee7990ee182d91db49189df6229ce65b5e9d960da",
    "df6ff3dc46dfc0e29658391f501f038cdb50e0fdc573d4f8fc7c5dc562f47062",
    "df835dcf8d6c492c3d340604b9e58d8603d98cd5f90e754a3a85cf174488e17d",
    "df836d904a5c630ca9ab39705547eb538e28f24afe875905537a63f80debb24a",
    "e099f09ae5432663ec0c47f5dde89db42ab56f7f2d49c8d6238a32ca3ca089b5",
    "e30c2ea7a76f83b7c1a975ddc24286b675e714ebbbc72ccd5f0401730231ab57",
    "e368f5f8f6dafdcf471bc0be0eaf601d9d6d2e172344d2671d81234a91e2a63b",
    "e3dc18bf46424d38a1d56a2944ad185d8b47296788eddc12ae0db1448c87247b",
    "e7b98c6aa5b944e0b315d350d423f895ac9e44fb84f1534b18c2572370a67b9e",
    "e83998ab50d0885ae6b613e12762319128ae0eae2ef6d2db88207e207ca7475f",
    "e8ae3437b88a944c193577a2214cf77b751731fb549de4c7ecfe4f46c24f5733",
    "e9143a29033d9145afc1854ad835b976814bf560b245685a801450f52c288aec",
    "e99d55248f67be7623332be8dabcd143ce2495eb923860b4ed0d963621ece901",
    "e9ab14d7306a2d20eb8a0c166d5bb0ad784e2df357a6efcd86a8e8e4aa7ce027",
    "eba6fd0e1aec9c8bda8e4b8f7e4e540bf0bdd03a1e95217a2f096ac66a7fa1ae",
    "ebf1cce064da7d55332ebc443a3598172344057d32977862aac173131f366dfe",
    "edb54c4995086253499188d472b561cdc4dcdb267b3dd82ebaff3486742850a0",
    "ee6f01a92dd8063b3236964c9987e1a4310cb2f91d19f9c0162e815229f2608f",
    "efaac53150981b87b423ff27c8d864b4d4a5d6c78e8759a3d30ec632b0130a46",
    "eff26b18165ece9cd15978f5a124cd19afc08bfc76b4fda4ed11a35a66217051",
    "f177e7f92ca0491c7b15e54133fe430b1cb90bf169fd433f15d4b29dfcdef33d",
    "f18b4f0ef82e0d8fa9b924ba65dfafb26b20ead8d2d309da37ea828e07f35e20",
    "f3c96d3899b83d1745596fe74f3fc7aea5f44b7f6e68da39a1b2a1c8903e0ecd",
    "f4385182d166d5cbe59c9b4108f32fcae787e73a3591b688457afe6be46f6722",
    "f4c0c0c1893a7cfcb20ce872fb1c77aa8bf8beacfaad53a68a2e833ba0778d58",
    "f539f4a1aef87039121ad7565c12e601d225d77c2a390d4474b2576edec05ca1",
    "f5774877e0057713a8093078982383cea4165382b584e8a82c9a310e247d928c",
    "f6952d6eef555ddd87aca66e56b91530222d6e318414816f3ba7cf5bf694bf0f",
    "f6f7e983afc59354c91673d637c22072ec68f710794f899ae7472dff7b7508e4",
    "f8e36d2d19cf8690de3db30f8301ac194f510593068ce68e29406a7df78fce19",
    "f9d0d9b18ae9033a5ea36df19bf279b059e887a9ae785db81117bceaecc95933",
    "fa1597ae5dc4c56de579bb9b9aba291b46f04c36e2cfcfdc9d600cc17991e672",
    "fb54e9062429a93785559529beda15c55f62c29be22267811c0e8346c14846d3",
    "fc1789907b521deba70f43cd499c302972c5a27b17c0eb5dc0ab74452bcad069",
    "fc5669b52ce4e283ad1d5d182de88ff9faec6672bace84ac2ce4c083f54fe2bc",
    "fd70ad909b94deb27b460692084d9f2b1dbc9df3c6bcfd3caee571e707031e3f",
    "fd8711d30c801fa6969fa943d0766a7b2a76439946ab66d922e5002f53df382b",
    "fdca9cb0db1db5978e84a4e8c8c0e8bf21e85642a0792082e1a0de2ad8685459",
})


def is_gray(word):
    """True when ``word`` matches plaintext GRAY or hashed GRAY_DIGESTS."""
    if not isinstance(word, str) or not word or not word.isascii():
        return False
    w = word.strip().lower()
    if not w:
        return False
    if w in GRAY:
        return True
    return hashlib.sha256(w.encode("ascii")).hexdigest() in GRAY_DIGESTS


def is_blocked_name(word, reserved=None):
    """True when ``word`` is reserved, a CLI kind name, or sensitive."""
    if not isinstance(word, str) or not word or not word.isascii():
        return False
    w = word.strip().lower()
    reserved_set = RESERVED if reserved is None else reserved
    return w in reserved_set or w in CLI_KIND_NAMES or is_gray(w)


def _load(path=None):
    if path is None:
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.path.dirname(os.path.abspath(_load.__code__.co_filename))
        for cand in (os.path.join(here, "..", "references", "names.md"),
                     os.path.join(os.getcwd(), "references", "names.md")):
            if os.path.exists(cand):
                path = cand
                break
    names = {}
    group = theme = kw_zh = kw_en = None
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    for line in lines:
        line = line.rstrip("\n")
        if line.startswith("## "):
            group = line[3:].strip()
            names[group] = {"names": [], "keywords_zh": [], "keywords_en": [], "theme": ""}
        elif line.startswith("Theme:"):
            names[group]["theme"] = line[len("Theme:"):].strip()
        elif line.startswith("Keywords (zh):"):
            names[group]["keywords_zh"] = [k.strip() for k in line[len("Keywords (zh):"):].split("/") if k.strip()]
        elif line.startswith("Keywords (en):"):
            names[group]["keywords_en"] = [k.strip() for k in line[len("Keywords (en):"):].split("/") if k.strip()]
        elif line.startswith("- `"):
            m = re.match(r"- `([a-z]{4,6})`", line)
            if m:
                names[group]["names"].append(m.group(1))
    return names


NAMES = _load()


ROLE_RE = re.compile(r"^[a-z]{7,20}$")
TIERS = ("top", "mid", "low")
_ROLE_ROW = re.compile(
    r"^\|\s*`([^`]+)`\s*\|\s*(top|mid|low)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*"
    r"(?:\|\s*([^|]*?)\s*(?:\|\s*([^|]*?)\s*)?)?\|\s*$")


def _load_roles(path=None):
    if path is None:
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.path.dirname(os.path.abspath(
                _load_roles.__code__.co_filename))
        for cand in (os.path.join(here, "..", "references", "roles.md"),
                     os.path.join(os.getcwd(), "references", "roles.md")):
            if os.path.exists(cand):
                path = cand
                break
    roles = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = _ROLE_ROW.match(line)
            if m:
                roles[m.group(1)] = {"tier": m.group(2), "group": m.group(3),
                                     "duty": m.group(4),
                                     "forbid": (m.group(5) or "").strip(),
                                     "deliverable": (m.group(6) or "").strip()}
    for role in roles:
        if not ROLE_RE.match(role):
            raise ValueError(f"invalid role name: {role!r}")
    return roles


ROLES = _load_roles()


def tier_of(role):
    meta = ROLES.get(role or "")
    return meta["tier"] if meta else None


_FORMATION_ROW = re.compile(
    r"^\|\s*`([a-z][a-z-]*)`\s*\|\s*[^|`]*`([a-z][a-z-]*)`\s*\|\s*`([a-z][a-z-]*)`\s*\|\s*$")


def _load_formations(path=None):
    if path is None:
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.path.dirname(os.path.abspath(
                _load_formations.__code__.co_filename))
        for cand in (os.path.join(here, "..", "references", "roles.md"),
                     os.path.join(os.getcwd(), "references", "roles.md")):
            if os.path.exists(cand):
                path = cand
                break
    formations = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = _FORMATION_ROW.match(line)
            if not m:
                continue
            name, position, role = m.groups()
            for kind, key in (("formation", name), ("position", position)):
                if not NAME_KEY_RE.fullmatch(key):
                    # matched by the loose row regex on purpose: a row with a
                    # hyphenated key must fail loudly, not vanish silently
                    raise ValueError(
                        f"invalid {kind} name {key!r} in roles.md; expected "
                        "^[a-z]{4,20}$ (no hyphen: `-` separates label fields)")
            if role not in ROLES:
                raise ValueError(
                    f"unknown role in formation {name!r}: {role!r}")
            formations.setdefault(name, {})[position] = role
    return formations


# A formation name and a position key are names too: `-` is the label
# separator (`hao-<name>-<role>`), so neither may contain one.
NAME_KEY_RE = re.compile(r"^[a-z]{4,20}$")

FORMATIONS = _load_formations()


def formation_of(name):
    return FORMATIONS.get(name)
