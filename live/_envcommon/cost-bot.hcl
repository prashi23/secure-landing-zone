# Build the Lambda first: make cost-bot-zip

terraform {
  source = "${get_repo_root()}//modules/cost-bot"
}

inputs = {
  lambda_zip_path = "${get_repo_root()}/cost-bot/dist/cost-bot.zip"
}
