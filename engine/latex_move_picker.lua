local fen = os.getenv("FEN") or ""
local legal_moves_raw = os.getenv("LEGAL_MOVES") or ""
local output_file = os.getenv("BESTMOVE_FILE") or "bestmove.txt"
local jitter = tonumber(os.getenv("MOVE_JITTER") or "0") or 0
local seed = tonumber(os.getenv("ENGINE_SEED") or "0") or 0

local function split_whitespace(text)
  local out = {}
  for token in string.gmatch(text, "%S+") do
    out[#out + 1] = token
  end
  return out
end

local legal_moves = split_whitespace(legal_moves_raw)
local fallback_move = legal_moves[1] or ""

local function write_bestmove(move)
  local handle = io.open(output_file, "w")
  if handle then
    handle:write(move or "", string.char(10))
    handle:close()
  end
end

if fen == "" or #legal_moves == 0 then
  write_bestmove(fallback_move)
  return
end

local files = "abcdefgh"
local piece_value = { p = 100, n = 320, b = 330, r = 500, q = 900, k = 0 }
local board = {}

local function square(file_idx, rank_idx)
  return string.sub(files, file_idx, file_idx) .. tostring(rank_idx)
end

local function parse_fen_board(fen_board)
  local rank = 8
  local file = 1
  for i = 1, #fen_board do
    local ch = string.sub(fen_board, i, i)
    if ch == "/" then
      rank = rank - 1
      file = 1
    else
      local empty_count = tonumber(ch)
      if empty_count then
        file = file + empty_count
      else
        if file >= 1 and file <= 8 and rank >= 1 and rank <= 8 then
          board[square(file, rank)] = ch
        end
        file = file + 1
      end
    end
  end
end

local fen_board, side_to_move, _castling, _ep, _halfmove, fullmove = string.match(
  fen,
  "([^%s]+)%s+([wb])%s+([^%s]+)%s+([^%s]+)%s+(%d+)%s+(%d+)"
)

if not fen_board then
  write_bestmove(fallback_move)
  return
end

parse_fen_board(fen_board)
fullmove = tonumber(fullmove or "1") or 1

local function idx_file(square_name)
  return string.byte(string.sub(square_name, 1, 1)) - string.byte("a") + 1
end

local function idx_rank(square_name)
  return tonumber(string.sub(square_name, 2, 2))
end

local function is_white_piece(piece)
  return piece and piece:match("%u")
end

local function is_own_piece(piece)
  if not piece then
    return false
  end
  if side_to_move == "w" then
    return is_white_piece(piece) ~= nil
  end
  return is_white_piece(piece) == nil
end

local function absolute_piece_value(piece)
  if not piece then
    return 0
  end
  return piece_value[string.lower(piece)] or 0
end

local function deterministic_noise(text, amplitude)
  if amplitude <= 0 then
    return 0
  end
  local hash = (2166136261 + seed) & 0xffffffff
  for i = 1, #text do
    hash = (hash ~ string.byte(text, i)) & 0xffffffff
    hash = (hash * 16777619) & 0xffffffff
  end
  local span = (2 * amplitude) + 1
  return (hash % span) - amplitude
end

local function center_bonus(square_name)
  local file = idx_file(square_name)
  local rank = idx_rank(square_name)
  if not file or not rank then
    return 0
  end
  local distance = math.abs(file - 4.5) + math.abs(rank - 4.5)
  return math.floor((4.0 - distance) * 6.0)
end

local function development_bonus(piece, from_square, to_square)
  local from_rank = idx_rank(from_square) or 0
  local to_rank = idx_rank(to_square) or 0
  local from_file = idx_file(from_square) or 0
  local to_file = idx_file(to_square) or 0
  local p = string.lower(piece or "")

  if p == "p" then
    if side_to_move == "w" then
      return math.max(0, to_rank - from_rank) * 10
    end
    return math.max(0, from_rank - to_rank) * 10
  end

  if p == "n" or p == "b" then
    local home_rank = side_to_move == "w" and 1 or 8
    if from_rank == home_rank then
      return 12
    end
  end

  if p == "k" then
    if (from_square == "e1" and (to_square == "g1" or to_square == "c1"))
      or (from_square == "e8" and (to_square == "g8" or to_square == "c8"))
    then
      return 80
    end
    if fullmove < 15 then
      return -25
    end
  end

  return math.min(6, math.abs(to_file - from_file) + math.abs(to_rank - from_rank))
end

local function mvv_lva(captured_piece, moving_piece)
  return (absolute_piece_value(captured_piece) * 14) - (absolute_piece_value(moving_piece) * 2)
end

local function promotion_bonus(promotion_piece)
  if not promotion_piece or promotion_piece == "" then
    return 0
  end
  return (piece_value[string.lower(promotion_piece)] or 0) * 10
end

local function evaluate_move(move)
  local from_square, to_square, promotion = string.match(move, "^([a-h][1-8])([a-h][1-8])([qrbn]?)$")
  if not from_square then
    return -1000000000
  end

  local moving_piece = board[from_square]
  local captured_piece = board[to_square]

  if not is_own_piece(moving_piece) then
    return -1000000000
  end

  local score = 0
  score = score + center_bonus(to_square)
  score = score + development_bonus(moving_piece, from_square, to_square)
  score = score + mvv_lva(captured_piece, moving_piece)
  score = score + promotion_bonus(promotion)

  local moving_type = string.lower(moving_piece)
  if moving_type == "q" and fullmove < 10 then
    score = score - 12
  elseif moving_type == "n" then
    score = score + 8
  elseif moving_type == "b" then
    score = score + 4
  end

  score = score + deterministic_noise(fen .. "|" .. move, jitter)
  return score
end

local best_move = fallback_move
local best_score = -1000000000

for _, move in ipairs(legal_moves) do
  local score = evaluate_move(move)
  if score > best_score then
    best_score = score
    best_move = move
  elseif score == best_score and deterministic_noise(move, 1) > 0 then
    best_move = move
  end
end

write_bestmove(best_move)
