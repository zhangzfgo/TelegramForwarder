import logging
from telethon import Button
from filters.base_filter import BaseFilter
from utils.topics import forum_peer
from utils.link_button import configured_link_button
import traceback
logger = logging.getLogger(__name__)

class ReplyFilter(BaseFilter):
    """
    回复过滤器，用于处理媒体组消息的链接及评论区按钮
    由于媒体组消息无法直接添加按钮，此过滤器会使用bot回复已转发的消息，并附带按钮
    """
    
    async def _process(self, context):
        """
        处理媒体组消息的评论区按钮
        
        Args:
            context: 消息上下文
            
        Returns:
            bool: 是否继续处理
        """
        try:
            if not context.rule or context.rule.enable_only_push:
                return True
                
            # 只处理媒体组消息
            if not context.is_media_group:
                return True
                
            button = configured_link_button(context.rule)
            comment_link = context.comment_link if context.rule.enable_comment_button else None
            if not (button or comment_link) or not context.forwarded_messages:
                return True
                
            # 使用bot客户端（context.client）
            client = context.client
            
            # 获取目标聊天信息
            rule = context.rule
            target_chat = rule.target_chat
            target_chat_id = int(target_chat.telegram_chat_id)
            if rule.target_topic_id:
                target_chat_id = forum_peer(target_chat_id)
            
            # 获取已转发的第一条消息ID
            first_forwarded_msg = context.forwarded_messages[0]
            
            buttons = []
            if comment_link:
                buttons.append([Button.url("💬 查看评论区", comment_link)])
            if button:
                buttons.append([Button.url(button['text'], button['url'])])
            
            # 回复已转发的媒体组消息
            logger.info(f"正在给已转发的媒体组消息 {first_forwarded_msg.id} 发送链接按钮回复")
            
            # 发送回复消息，附带评论区按钮
            await client.send_message(
                entity=target_chat_id,
                message="🔗 相关链接" if button else "💬 评论区",
                buttons=buttons,
                reply_to=first_forwarded_msg.id,
            )
            logger.info("成功发送链接按钮回复")
                
            return True
            
        except Exception as e:
            logger.error(f"ReplyFilter处理消息时出错: {str(e)}")

            logger.error(traceback.format_exc())
            context.errors.append('发送相册底部按钮失败')
            return False
